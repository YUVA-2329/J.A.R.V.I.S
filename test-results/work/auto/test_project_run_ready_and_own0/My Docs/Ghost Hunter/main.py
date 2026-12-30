import http.server
print('up', flush=True)
http.server.HTTPServer(('127.0.0.1', 39100), http.server.SimpleHTTPRequestHandler).serve_forever()
