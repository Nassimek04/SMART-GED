export const MAX_CAMERA_PAGES = 8;
export const MAX_CAPTURE_BYTES = 20 * 1024 * 1024;
export const MAX_CAPTURE_SIDE = 4_000;
export const MAX_CAPTURE_PIXELS = 10_000_000;

export interface CapturedPage {
  blob: Blob;
  width: number;
  height: number;
  rotation: number;
  preview: string;
}

export function encodePng(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob(blob => {
      if (blob) resolve(blob);
      else reject(new Error("Impossible de créer l'image."));
    }, 'image/png');
  });
}

async function pageImage(page: CapturedPage) {
  const swapped = page.rotation % 180 !== 0;
  const width = swapped ? page.height : page.width;
  const height = swapped ? page.width : page.height;
  if (!page.rotation) return { blob: page.blob, width, height };

  const bitmap = await createImageBitmap(page.blob);
  const canvas = document.createElement('canvas');
  try {
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    if (!context) throw new Error("Impossible de pivoter l'image.");
    context.translate(width / 2, height / 2);
    context.rotate(page.rotation * Math.PI / 180);
    context.drawImage(bitmap, -page.width / 2, -page.height / 2);
    return { blob: await encodePng(canvas), width, height };
  } finally {
    bitmap.close();
    canvas.width = canvas.height = 0;
  }
}

export async function cameraFile(pages: CapturedPage[]): Promise<File> {
  let blob: Blob;
  if (pages.length === 1) {
    blob = (await pageImage(pages[0])).blob;
  } else {
    const { jsPDF } = await import('jspdf');
    // The same 220 dpi as the OCR reader: embed all captured pixels without
    // resampling, and map them to an appropriately sized PDF canvas.
    const pointPerPixel = 72 / 220;
    let pdf: InstanceType<typeof jsPDF> | undefined;
    for (const page of pages) {
      const image = await pageImage(page);
      const width = image.width * pointPerPixel;
      const height = image.height * pointPerPixel;
      const format: [number, number] = [width, height];
      const orientation = width > height ? 'landscape' : 'portrait';
      if (pdf) pdf.addPage(format, orientation);
      else pdf = new jsPDF({ unit: 'pt', format, orientation, compress: true });
      pdf.addImage(
        new Uint8Array(await image.blob.arrayBuffer()), 'PNG',
        0, 0, width, height, `page-${pdf.getNumberOfPages()}`, 'FAST',
      );
    }
    blob = pdf!.output('blob');
  }
  if (blob.size > MAX_CAPTURE_BYTES) {
    throw new Error('Le fichier final dépasse 20 Mio. Retirez une page avant de réessayer.');
  }
  const extension = pages.length === 1 ? 'png' : 'pdf';
  return new File([blob], `capture-camera.${extension}`, { type: blob.type });
}
