from pathlib import Path


APP_JS = Path(__file__).parents[1] / "frontend" / "js" / "app.js"


def test_frontend_restores_an_active_job_after_refresh():
    source = APP_JS.read_text()
    assert "CURRENT_JOB_KEY" in source
    assert "restoreActiveJob" in source
    assert "connectProgress(jobId)" in source
