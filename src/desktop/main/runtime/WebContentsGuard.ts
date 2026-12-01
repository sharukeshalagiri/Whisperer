/** A cancellable Electron event, reduced to the part the guard calls. */
export interface PreventableEvent {
  preventDefault(): void;
}

/** The web-contents operations the guard needs, so it can be tested without Electron. */
export interface GuardedWebContents {
  on(event: 'will-navigate' | 'will-redirect' | 'will-attach-webview', listener: (event: PreventableEvent) => void): unknown;
  on(event: 'devtools-opened', listener: () => void): unknown;
  setWindowOpenHandler(handler: () => { action: 'deny' }): void;
  closeDevTools(): void;
}

/** Where the guard may be installed: Electron's `app`, reduced to one event. */
export interface WebContentsSource {
  on(event: 'web-contents-created', listener: (event: unknown, contents: GuardedWebContents) => void): unknown;
}

/** How strict the guard is for this build. */
export interface WebContentsGuardOptions {
  /** Whether a DevTools window may stay open. Off in packaged builds. */
  readonly allowDevTools: boolean;
}

/**
 * Deny every way a web contents could leave the packaged app or gain a second frame.
 *
 * Navigation, redirects, pop-ups and `<webview>` attachment are refused. In packaged builds a
 * DevTools window is closed as soon as it opens, because DevTools in an app that holds
 * Accessibility or input permissions is a control channel.
 */
export function guardWebContents(contents: GuardedWebContents, options: WebContentsGuardOptions): void {
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  contents.on('will-navigate', (event) => event.preventDefault());
  contents.on('will-redirect', (event) => event.preventDefault());
  contents.on('will-attach-webview', (event) => event.preventDefault());
  if (!options.allowDevTools) contents.on('devtools-opened', () => contents.closeDevTools());
}

/** Apply `guardWebContents` to every web contents the app ever creates, including ones it did not create on purpose. */
export function installWebContentsGuard(source: WebContentsSource, options: WebContentsGuardOptions): void {
  source.on('web-contents-created', (_event, contents) => guardWebContents(contents, options));
}
