export const knowledgeSpace = import.meta.env.VITE_KNOWLEDGE_SPACE || "customer-knowledge";

export function isSourceUrl(url) {
  return typeof url === "string" && /^https?:\/\//i.test(url);
}
