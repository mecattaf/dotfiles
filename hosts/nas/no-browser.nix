# No browser on the NAS (Tom, 2026-12-31): one headless Chrome is enough to
# starve the agents that run here. Browser work goes to the Strix.
# tests/nas-no-browser keeps browsers out of the system closure. These
# variables stop the two tools that download their own: Playwright installs to
# and launches from PLAYWRIGHT_BROWSERS_PATH, Puppeteer from
# PUPPETEER_CACHE_DIR, and /var/empty is immutable and empty.
{
  environment.sessionVariables = {
    PLAYWRIGHT_BROWSERS_PATH = "/var/empty";
    PUPPETEER_SKIP_DOWNLOAD = "1";
    PUPPETEER_CACHE_DIR = "/var/empty";
  };
}
