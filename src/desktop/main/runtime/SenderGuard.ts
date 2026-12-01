/** The Electron objects needed to verify an IPC caller without importing Electron. */
export interface IpcSenderEvent {
  sender: object;
  senderFrame: SenderFrame;
}

/** The part of a frame the guard reads: identity, and the URL it has loaded. */
export interface SenderFrame {
  readonly url: string;
}

/** The narrow web-contents identity used for main-frame authorization. */
export interface OwnedWebContents {
  mainFrame: object;
}

/** The only origin app content is served from, through the privileged protocol. */
const APP_PROTOCOL = 'whisperer:';
const APP_HOST = 'local';

/** Returns whether a frame URL is packaged app content served from `whisperer://local`. */
export function isAppFrameUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === APP_PROTOCOL && parsed.host === APP_HOST && parsed.username === '' && parsed.password === '';
  } catch {
    return false;
  }
}

/**
 * Confines IPC handlers to the main frame of application windows created by this runtime.
 *
 * Frame identity alone is not enough: a window's main frame could, after a navigation bug, hold
 * other content. Each call also requires the frame to show packaged app content (audit B4).
 */
export class SenderGuard {
  /** Creates a guard which queries the current owned window contents for every check. */
  constructor(private readonly ownedContents: () => Iterable<OwnedWebContents>) {}

  /** Returns whether an event came from the app-origin main frame of an owned application window. */
  allows(event: IpcSenderEvent): boolean {
    if (!isAppFrameUrl(event.senderFrame.url)) return false;
    for (const contents of this.ownedContents()) {
      if (contents === event.sender && contents.mainFrame === event.senderFrame) {
        return true;
      }
    }
    return false;
  }
}
