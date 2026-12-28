import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DocumentPreview } from './DocumentPreview';
import { apiClient, ApiError } from '../api/client';

vi.mock('../api/client', () => ({
  apiClient: {
    previewDocumentVersion: vi.fn(),
  },
  ApiError: class extends Error {
    constructor(
      public status: number,
      message: string
    ) {
      super(message);
      this.name = 'ApiError';
    }
  },
}));

const pdfMocks = vi.hoisted(() => ({
  getDocument: vi.fn(),
  getPage: vi.fn(),
  getViewport: vi.fn(),
  render: vi.fn(),
  pageCancel: vi.fn(),
  docDestroy: vi.fn(async () => undefined),
  taskDestroy: vi.fn(async () => undefined),
}));

vi.mock('pdfjs-dist', () => ({
  GlobalWorkerOptions: {},
  AnnotationMode: { DISABLE: 0, ENABLE: 1, ENABLE_FORMS: 2 },
  getDocument: pdfMocks.getDocument,
}));

const previewMock = vi.mocked(apiClient.previewDocumentVersion);

function setupPdfMocks() {
  pdfMocks.getViewport.mockImplementation(
    ({ scale, rotation }: { scale: number; rotation: number }) => {
      const sideways = rotation % 180 !== 0;
      return {
        width: (sideways ? 800 : 600) * scale,
        height: (sideways ? 600 : 800) * scale,
      };
    }
  );
  pdfMocks.render.mockImplementation(
    ({ canvas, viewport }: { canvas: HTMLCanvasElement; viewport: { width: number; height: number } }) => {
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      return { promise: Promise.resolve(), cancel: pdfMocks.pageCancel };
    }
  );
  pdfMocks.getPage.mockResolvedValue({
    rotate: 0,
    getViewport: pdfMocks.getViewport,
    render: pdfMocks.render,
  });
  pdfMocks.getDocument.mockImplementation(() => ({
    promise: Promise.resolve({
      numPages: 3,
      getPage: pdfMocks.getPage,
      destroy: pdfMocks.docDestroy,
    }),
    destroy: pdfMocks.taskDestroy,
  }));
}

describe('DocumentPreview', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setupPdfMocks();
    URL.createObjectURL = vi.fn(() => 'blob:preview-1');
    URL.revokeObjectURL = vi.fn();
  });

  it('renders an image with zoom, rotation, reset and URL cleanup', async () => {
    previewMock.mockResolvedValue({
      blob: new Blob(['img'], { type: 'image/png' }),
      contentType: 'image/png',
    });
    const { unmount } = render(
      <DocumentPreview documentId="doc-1" version={2} filename="facture.png" />
    );

    const img = await screen.findByAltText('facture.png');
    expect(img.getAttribute('src')).toBe('blob:preview-1');
    Object.defineProperties(img, {
      naturalWidth: { value: 800 },
      naturalHeight: { value: 1000 },
    });
    fireEvent.load(img);

    await userEvent.click(screen.getByRole('button', { name: 'Zoomer' }));
    expect(screen.getByText('125 %')).toBeTruthy();

    await userEvent.click(
      screen.getByRole('button', { name: 'Pivoter de 90 degrés' })
    );
    expect(img.style.transform).toContain('rotate(90deg)');
    expect(img.parentElement?.style.aspectRatio).toMatch(/^1\.25(?: \/ 1)?$/);

    await userEvent.click(
      screen.getByRole('button', { name: 'Réinitialiser la vue' })
    );
    expect(img.style.transform).toContain('rotate(0deg)');
    expect(screen.getByText('Ajusté au conteneur')).toBeTruthy();

    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:preview-1');
  });

  it('renders a PDF with page navigation, rotation and cleanup', async () => {
    previewMock.mockResolvedValue({
      blob: new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
      contentType: 'application/pdf',
    });
    const { unmount } = render(
      <DocumentPreview documentId="doc-1" version={1} filename="facture.pdf" />
    );

    expect(await screen.findByText('Page 1 sur 3')).toBeTruthy();
    expect(
      screen.getByLabelText('Page 1 du document PDF')
    ).toBeTruthy();
    await waitFor(() => expect(pdfMocks.render).toHaveBeenCalled());

    await userEvent.click(
      screen.getByRole('button', { name: 'Page suivante' })
    );
    expect(await screen.findByText('Page 2 sur 3')).toBeTruthy();
    expect(pdfMocks.getPage).toHaveBeenCalledWith(2);

    await userEvent.click(
      screen.getByRole('button', { name: 'Pivoter de 90 degrés' })
    );
    await waitFor(() =>
      expect(
        pdfMocks.getViewport.mock.calls.some(
          (c) => c[0].rotation === 90
        )
      ).toBe(true)
    );

    const scaleBefore =
      pdfMocks.getViewport.mock.calls.at(-1)?.[0].scale ?? 0;
    await userEvent.click(screen.getByRole('button', { name: 'Zoomer' }));
    await waitFor(() => {
      const lastScale =
        pdfMocks.getViewport.mock.calls.at(-1)?.[0].scale ?? 0;
      expect(lastScale).toBeGreaterThan(scaleBefore);
    });

    unmount();
    expect(pdfMocks.pageCancel).toHaveBeenCalled();
    expect(pdfMocks.taskDestroy).toHaveBeenCalled();
  });

  it('shows download fallback for unsupported content', async () => {
    previewMock.mockResolvedValue({
      blob: new Blob(['texte']),
      contentType: 'text/plain',
    });
    const onDownload = vi.fn();
    render(
      <DocumentPreview
        documentId="doc-1"
        version={1}
        onDownload={onDownload}
      />
    );

    expect(
      await screen.findByText(/pas pris en charge pour ce format/)
    ).toBeTruthy();
    await userEvent.click(
      screen.getByRole('button', { name: 'Télécharger le fichier' })
    );
    expect(onDownload).toHaveBeenCalledOnce();
  });

  it('shows a clear French error on 415 with download fallback', async () => {
    previewMock.mockRejectedValue(
      new ApiError(415, 'Aperçu non pris en charge pour ce fichier.')
    );
    render(
      <DocumentPreview
        documentId="doc-1"
        version={1}
        onDownload={() => undefined}
      />
    );

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('pas pris en charge');
    expect(
      screen.getByRole('button', { name: 'Télécharger le fichier' })
    ).toBeTruthy();
  });

  it('shows an unavailable message on 404', async () => {
    previewMock.mockRejectedValue(
      new ApiError(404, 'Document introuvable.')
    );
    render(<DocumentPreview documentId="doc-1" version={9} />);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('introuvable');
    expect(previewMock).toHaveBeenCalledWith(
      'doc-1',
      9,
      expect.any(AbortSignal)
    );
  });
});
