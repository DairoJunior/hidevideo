"""Desktop entry point for the smaller first-run preparation package."""

import json
import logging
import os

from desktop.bootstrap import prepare_models
from desktop.paths import configure_runtime, resource_root
from desktop.server import LOOPBACK_HOST, find_free_port, start_server, wait_until_ready

logger = logging.getLogger(__name__)


LOADING_HTML = """
<!doctype html><meta charset="utf-8"><title>Preparando Hide Ads</title>
<style>
body{margin:0;background:#11131b;color:#eef0ff;font:16px -apple-system,sans-serif;display:grid;place-items:center;height:100vh}
main{width:min(520px,80vw)} h1{color:#7474ff} progress{width:100%;height:18px} p{color:#a9acc3}
</style><main><h1>Preparando o Hide Ads</h1><p id="status">Preparando recursos necessários…</p>
<progress id="progress" max="14" value="0"></progress><p>Downloads grandes serão verificados com segurança. Isso acontece apenas na primeira execução.</p></main>
"""


def progress_script(current: int, total: int) -> str:
    status = json.dumps(f"Preparando recursos {current} de {total}")
    return (
        f"document.querySelector('#progress').max={int(total)};"
        f"document.querySelector('#progress').value={int(current)};"
        f"document.querySelector('#status').textContent={status};"
    )


def friendly_error_html(_exc: Exception) -> str:
    return (
        "<body style='background:#11131b;color:#fff;font:16px sans-serif;padding:40px'>"
        "<h1>Não foi possível concluir a preparação</h1>"
        "<p>Verifique sua conexão e tente abrir o aplicativo novamente.</p></body>"
    )


def main() -> None:
    os.environ["ADVERSARIAL_VIDEO_MODEL_MODE"] = "first-run"
    paths = configure_runtime()
    manifest = resource_root() / "manifest" / "model_manifest.json"

    import webview

    window = webview.create_window(
        "Hide Ads — Preparação inicial", html=LOADING_HTML,
        width=720, height=480, min_size=(620, 420),
    )

    def prepare_and_launch():
        try:
            def progress(current, total, _model_id):
                window.evaluate_js(progress_script(current, total))

            prepare_models(manifest, paths.model_root, progress)
            port = find_free_port()
            url = f"http://{LOOPBACK_HOST}:{port}/"
            server, thread = start_server(port)
            window.events.closed += lambda: setattr(server, "should_exit", True)
            wait_until_ready(url)
            window.load_url(url)
        except Exception as exc:
            logger.exception("First-run resource preparation failed")
            window.load_html(friendly_error_html(exc))

    webview.start(prepare_and_launch)


if __name__ == "__main__":
    main()
