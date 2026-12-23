"""Serves the built frontend so that an update shows up the next time someone opens or looks at it."""
import re
from pathlib import Path
from typing import Optional

from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

FOLDER = Path(__file__).resolve().parent.parent / "frontend-dist"


class Page(StaticFiles):
    """Without these headers a browser guesses how long it may show an old page without asking."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        # Vite puts a hash of the content in the names of these files, so they never change
        is_forever = Path(path).parts[:1] == ("assets",) and response.status_code in (200, 304)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if is_forever else "no-cache"
        return response


def current_script() -> Optional[str]:
    """The file name of the page's script, by which an open page can tell that it is out of date."""
    try:
        found = re.search(r'src="[^"]*assets/([^"/]+\.js)"', (FOLDER / "index.html").read_text(encoding="utf-8"))
    except OSError:  # not built: the development server serves the page
        return None
    return found and found[1]
