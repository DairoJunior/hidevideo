"""Native-only bootstrap JavaScript for establishing the HttpOnly local cookie."""

import json


def bootstrap_script(launch_secret):
    encoded = json.dumps(launch_secret)
    return f"""(async () => {{
      let launchToken = {encoded};
      try {{
        const response = await fetch('/api/local/bootstrap', {{
          method: 'POST',
          headers: {{'Content-Type': 'application/json'}},
          credentials: 'same-origin',
          body: JSON.stringify({{launch_token: launchToken}})
        }});
        if (!response.ok) throw new Error('Falha ao iniciar sessão local');
        launchToken = '';
        location.replace('/');
      }} catch (error) {{
        launchToken = '';
        document.body.textContent = 'Não foi possível iniciar a sessão local segura.';
      }}
    }})()"""
