import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icons";

function ImageViewer({ image, onClose }) {
  const dialog = useRef(null);
  useEffect(() => {
    dialog.current.showModal();
  }, []);

  return (
    <dialog
      ref={dialog}
      className="manual-viewer"
      aria-label={image.caption}
      onClose={onClose}
      onKeyDown={(event) => event.stopPropagation()}
      onClick={(event) => {
        if (event.target === dialog.current) dialog.current.close();
      }}
    >
      <div className="manual-viewer__toolbar">
        <a href={image.url} target="_blank" rel="noreferrer">
          Открыть оригинал <Icon name="external" size={15} />
        </a>
        <button type="button" onClick={() => dialog.current.close()}>Закрыть</button>
      </div>
      <img src={image.url} alt={image.caption} />
    </dialog>
  );
}

function ManualImage({ image, onOpen }) {
  const [unavailable, setUnavailable] = useState(false);
  const inline = image.inline_offset != null;
  if (unavailable) return inline ? image.caption : null;

  return (
    <button
      type="button"
      className={inline ? "manual-icon" : "manual-preview"}
      aria-label={`Увеличить — ${image.caption}`}
      aria-haspopup="dialog"
      onClick={() => onOpen(image)}
    >
      <img src={image.url} alt={image.caption} loading="lazy" onError={() => setUnavailable(true)} />
      {!inline && <span><Icon name="search" size={16} /></span>}
    </button>
  );
}

export function IllustratedLine({ text, images }) {
  const [opened, setOpened] = useState(null);
  // Позиции из Python заданы в символах Unicode, а не в кодовых единицах UTF-16.
  const chars = Array.from(text);
  const inline = [];
  const screenshots = [];
  let start = 0;
  for (const image of images) {
    const offset = image.inline_offset;
    if (offset == null) {
      screenshots.push(<ManualImage key={image.url} image={image} onOpen={setOpened} />);
      continue;
    }
    const end = offset + Array.from(image.caption).length;
    if (offset < start || chars.slice(offset, end).join("") !== image.caption) continue;
    inline.push(chars.slice(start, offset).join(""));
    inline.push(<ManualImage key={offset} image={image} onOpen={setOpened} />);
    start = end;
  }

  return (
    <>
      <p>{inline}{chars.slice(start).join("")}</p>
      {screenshots}
      {opened && <ImageViewer image={opened} onClose={() => setOpened(null)} />}
    </>
  );
}
