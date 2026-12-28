import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CameraAcquisition } from './CameraAcquisition';

const getUserMedia = vi.fn();

function renderCamera() {
  return render(<CameraAcquisition onFile={vi.fn()} onCancel={vi.fn()} disabled={false} />);
}

describe('CameraAcquisition', () => {
  beforeEach(() => {
    getUserMedia.mockReset();
    vi.stubGlobal('isSecureContext', true);
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true, value: { getUserMedia, enumerateDevices: vi.fn().mockResolvedValue([]) },
    });
  });

  afterEach(() => {
    Reflect.deleteProperty(navigator, 'mediaDevices');
    vi.unstubAllGlobals();
  });

  it('only requests explicit camera permission and reports denial', async () => {
    getUserMedia.mockRejectedValue(new DOMException('Test', 'NotAllowedError'));
    renderCamera();
    expect(getUserMedia).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole('combobox', { name: 'Caméra' }), { target: { value: 'front' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ouvrir la caméra' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Accès à la caméra refusé');
    expect(getUserMedia).toHaveBeenCalledWith({
      audio: false,
      video: expect.objectContaining({ facingMode: { ideal: 'user' } }),
    });
  });

  it('releases tracks if permission resolves after unmount', async () => {
    const stop = vi.fn();
    let resolve: (value: unknown) => void = () => {};
    getUserMedia.mockReturnValue(new Promise(settle => { resolve = settle; }));
    const view = renderCamera();
    fireEvent.click(screen.getByRole('button', { name: 'Ouvrir la caméra' }));
    view.unmount();
    await act(async () => resolve({ getTracks: () => [{ stop }] }));
    expect(stop).toHaveBeenCalledOnce();
  });

  it('does not ask for permission on an insecure origin', () => {
    vi.stubGlobal('isSecureContext', false);
    renderCamera();
    fireEvent.click(screen.getByRole('button', { name: 'Ouvrir la caméra' }));
    expect(screen.getByRole('alert')).toHaveTextContent('HTTPS ou localhost');
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});
