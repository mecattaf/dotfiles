# No browser on the NAS (Tom, 2026-12-31): one headless Chrome is enough to
# starve the agents that run here. Browser work goes to the Strix.
# tests/nas-no-browser keeps browsers out of the system closure. These
# variables stop the two tools that download their own: Playwright and
# Puppeteer install to, and launch from, this directory. /var/empty is
# immutable, so it can never be created and the error names the reason. Plain
# /var/empty would not do: Playwright retries its lock file there for 10 minutes.
let
  nowhere = "/var/empty/no-browser-on-the-nas";
in
{
  environment.sessionVariables = {
    PLAYWRIGHT_BROWSERS_PATH = nowhere;
    PUPPETEER_SKIP_DOWNLOAD = "1";
    PUPPETEER_CACHE_DIR = nowhere;
  };
}
