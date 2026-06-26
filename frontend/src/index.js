// Little Ummah dashboard is a static site served from /public.
// The React entry is intentionally a no-op so it never interferes with the static page.
const rootEl = document.getElementById("root");
if (rootEl) {
  // eslint-disable-next-line no-console
  console.log("React root present (unused in static dashboard mode).");
}
