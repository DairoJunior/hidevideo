"""Desktop entry point for the smaller first-run preparation package."""

import html
import os

from desktop.bootstrap import prepare_models
from desktop.paths import configure_runtime, resource_root
from desktop.server import LOOPBACK_HOST, find_free_port, start_server, wait_until_ready


LOADING_HTML = """
<!doctype html><meta charset="utf-8"><title>Preparando Hide Ads</title>
<style>
body{margin:0;background:#11131b;color:#eef0ff;font:16px -apple-system,sans-serif;display:grid;place-items:center;height:100vh}
main{width:min(520px,80vw)} h1{color:#7474ff} progress{width:100%;height:18px} p{color:#a9acc3}
</style><main><h1>Preparando o Hide Ads</h1><p id="status">Verificando os modelos…</p>
<progress id="progress" max="14" value="0"></progress><p>Isso acontece apenas na primeira execução.</p></main>
"""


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
            def progress(current, total, model_id):
                safe_id = html.escape(model_id, quote=True)
                window.evaluate_js(
                    f"document.querySelector('#progress').max={total};"
                    f"document.querySelector('#progress').value={current};"
                    f"document.querySelector('#status').textContent='Modelo {current}/{total}: {safe_id}';"
                )

            prepare_models(manifest, paths.model_root, progress)
            port = find_free_port()
            url = f"http://{LOOPBACK_HOST}:{port}/"
            server, thread = start_server(port)
            window.events.closed += lambda: setattr(server, "should_exit", True)
            wait_until_ready(url)
            window.load_url(url)
        except Exception as exc:
            message = html.escape(str(exc), quote=True)
            window.load_html(
                f"<body style='background:#11131b;color:#fff;font:16px sans-serif;padding:40px'>"
                f"<h1>Não foi possível preparar os modelos</h1><p>{message}</p></body>"
            )

    webview.start(prepare_and_launch)


if __name__ == "__main__":
    main()
