import http from "node:http";
import path from "node:path";
import { readFile } from "node:fs/promises";

// Test-only static host. It has no proxy and never starts the application backend.
export default async function setup(config) {
  const root = path.resolve(config.metadata.staticDirectory);
  const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".png": "image/png" };
  const server = http.createServer(async (req, res) => {
    try {
      const pathname = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
      if (pathname === "/api" || pathname.startsWith("/api/")) { res.writeHead(404).end(); return; }
      const filename = path.resolve(root, "." + (pathname === "/" ? "/index.html" : pathname));
      if (!filename.startsWith(root + path.sep)) { res.writeHead(403).end(); return; }
      const content = await readFile(filename);
      res.writeHead(200, { "Content-Type": types[path.extname(filename)] || "application/octet-stream" });
      res.end(content);
    } catch { res.writeHead(404).end(); }
  });
  await new Promise((resolve, reject) => { server.once("error", reject); server.listen(config.metadata.port, "127.0.0.1", resolve); });
  return async () => { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); };
}

