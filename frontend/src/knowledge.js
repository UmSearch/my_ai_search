import { DEMO_MODE } from "./demo/config";
export const knowledgeSpace = DEMO_MODE ? "presentation-demo-v1" : import.meta.env.VITE_KNOWLEDGE_SPACE || "customer-knowledge";

export function isSourceUrl(url) {
  if (DEMO_MODE) return url === "/demo-guide.html";
  return typeof url === "string" && (
    /^https?:\/\//i.test(url) ||
    /^\/api\/v1\/knowledge-assets\/[a-zA-Z0-9._-]+(?:#page=\d+)?$/.test(url)
  );
}


