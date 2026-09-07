# Headers every upstream needs.
#
# $http_host, not $host: nginx strips the port from $host, and the WebSocket
# origin check compares the Host it is given against the Origin the browser
# sent — which does carry the port. Forwarding the Host verbatim is what a
# transparent proxy should do anyway, and Cloudflare does the same in
# production.
proxy_set_header Host $http_host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
