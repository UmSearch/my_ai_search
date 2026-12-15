import { isSourceUrl } from "../knowledge";
import { IllustratedLine } from "./IllustratedLine";

export function Sources({ sources = [] }) {
  return <ul className="support-sources">{sources.filter(source => isSourceUrl(source.url)).map((source, index) => <li key={index}><a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>{source.quote && <blockquote>{source.quote}</blockquote>}</li>)}</ul>;
}

export function ReplyText({ text, messageId, illustrations = [] }) {
  const sources = [];
  const pictures = new Map();
  for (const image of illustrations) {
    if (!messageId || !/^[a-f0-9]{64}\.(png|jpg|gif|webp|bmp|tif)$/.test(image.filename)) continue;
    if (!pictures.has(image.line_index)) pictures.set(image.line_index, []);
    pictures.get(image.line_index).push({
      ...image,
      url: `/api/v1/knowledge-assets/answers/${encodeURIComponent(messageId)}/${image.filename}`,
    });
  }
  return <div className="support-reply">{text.split("\n").map((line, index) => {
    if (!line.trim()) return null;
    if (pictures.has(index)) {
      return <IllustratedLine key={index} text={line} images={pictures.get(index)} />;
    }
    const picture = line.match(/^!\[([^\]]*)\]\((\/api\/v1\/knowledge-assets\/[a-f0-9]{64}\.png)\)$/);
    if (picture) return <a key={index} href={picture[2]} target="_blank" rel="noreferrer"><img className="support-manual-image" src={picture[2]} alt={picture[1]} loading="lazy" /></a>;
    const match = line.match(/^(.*?):\s*((?:https?:\/\/|\/api\/)[^\s]+)$/);
    if (match && isSourceUrl(match[2])) {
      sources.push({ title: match[1], url: match[2] });
      return null;
    }
    return <p key={index}>{line}</p>;
  })}{sources.length > 0 && <details className="support-references"><summary>Источники ({sources.length})</summary><Sources sources={sources} /></details>}</div>;
}
