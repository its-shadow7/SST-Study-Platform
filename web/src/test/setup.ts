import '@testing-library/react';

// Mock matchMedia for jsdom
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => {},
  }),
});

// Mock IntersectionObserver (jsdom has no layout engine, so observed targets intersect cleanly unless overridden)
class MockIntersectionObserver {
  private callback: IntersectionObserverCallback;
  private disconnected = false;
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback;
  }
  observe = (target: Element) => {
    Promise.resolve().then(() => {
      if (!this.disconnected) {
        this.callback(
          [{ isIntersecting: true, target } as IntersectionObserverEntry],
          this as unknown as IntersectionObserver
        );
      }
    });
  };
  unobserve = () => {};
  disconnect = () => {
    this.disconnected = true;
  };
}
Object.defineProperty(window, 'IntersectionObserver', {
  writable: true,
  value: MockIntersectionObserver,
});

// Mock scrollTo
window.scrollTo = () => {};
Element.prototype.scrollIntoView = () => {};
