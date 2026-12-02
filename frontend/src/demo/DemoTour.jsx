import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { STEPS, stepMatches } from "./steps";
import "./demo.css";

const KEY = "ai-search-demo-tour-v1";
function readProgress() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY));
    const index = STEPS.findIndex(step => step.id === saved?.id);
    if (index >= 0) return { index, active: Boolean(saved.active) };
  } catch {}
  return { index: 0, active: true };
}

export default function DemoTour({ onHome }) {
  const [progress, setProgress] = useState(readProgress);
  const [compact, setCompact] = useState(false);
  const [rect, setRect] = useState(null);
  const [side, setSide] = useState("right");
  const [dock, setDock] = useState("top");
  const barRef = useRef(null);
  const positionStep = useRef(null);
  const step = STEPS[progress.index];
  const current = useRef(progress);
  current.current = progress;
  const advance = () => setProgress(value => value.index + 1 < STEPS.length ? { ...value, index: value.index + 1 } : { ...value, active: false });
  useEffect(() => {
    const observer = new ResizeObserver(() => {
      document.documentElement.style.setProperty("--demo-bar-height", `${barRef.current?.getBoundingClientRect().height || 42}px`);
    });
    if (barRef.current) observer.observe(barRef.current);
    return () => { observer.disconnect(); document.documentElement.style.removeProperty("--demo-bar-height"); };
  }, []);
  useEffect(() => {
    try { sessionStorage.setItem(KEY, JSON.stringify({ id: step.id, active: progress.active })); } catch {}
    document.documentElement.classList.add("is-demo");
    return () => document.documentElement.classList.remove("is-demo");
  }, [step.id, progress.active]);

  useEffect(() => {
    if (!progress.active) { setRect(null); return; }
    const index = progress.index;
    const accept = event => {
      if (current.current.index === index && current.current.active && stepMatches(step, event)) advance();
    };
    const request = event => accept(event.detail);
    // Capture navigation clicks before their handlers unmount the target.
    document.addEventListener("click", accept, true);
    window.addEventListener("demo:request", request);
    let frame;
    const measure = () => {
      const element = step.target && [...document.querySelectorAll(step.target)].find(node => node.getClientRects().length && !node.closest('[inert], [style*="display: none"]'));
      const box = element?.getBoundingClientRect();
      if (box && positionStep.current !== step.id) {
        setSide(box.left + box.width / 2 < window.innerWidth / 2 ? "right" : "left");
        setDock(window.innerWidth <= 700 && box.top < window.innerHeight * 0.4 ? "bottom" : "top");
        positionStep.current = step.id;
      }
      setRect(box && box.width && box.height ? { left: box.left, top: box.top, width: box.width, height: box.height } : null);
    };
    const queueMeasure = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(measure); };
    const observer = new MutationObserver(queueMeasure);
    observer.observe(document.getElementById("root"), { childList: true, subtree: true, attributes: true });
    window.addEventListener("resize", queueMeasure);
    document.addEventListener("scroll", queueMeasure, true);
    measure();
    return () => {
      observer.disconnect(); cancelAnimationFrame(frame);
      window.removeEventListener("resize", queueMeasure);
      document.removeEventListener("scroll", queueMeasure, true);
      document.removeEventListener("click", accept, true);
      window.removeEventListener("demo:request", request);
    };
  }, [progress.index, progress.active]);

  function recover() {
    window.dispatchEvent(new CustomEvent("demo:navigate", { detail: { scene: step.scene, section: step.section, panel: ["new", "admin"].includes(step.id) ? "history" : null } }));
    setTimeout(() => document.querySelector(step.target)?.scrollIntoView({ block: "nearest" }), 100);
  }
  function restart() {
    Object.keys(sessionStorage).filter(key => key.includes("presentation-demo-v1") && key.startsWith("support-")).forEach(key => sessionStorage.removeItem(key));
    onHome();
    window.dispatchEvent(new CustomEvent("demo:navigate", { detail: { scene: "chat" } }));
    setCompact(false); setProgress({ index: 0, active: true });
  }
  async function reset() {
    if (!window.confirm("Сбросить только учебные данные и начать обучение заново?")) return;
    const { createDemoStore } = await import("./store");
    createDemoStore().reset();
    // Remove only demo-owned UI state; production history is untouched.
    Object.keys(localStorage).filter(key => key.includes("presentation-demo-v1")).forEach(key => localStorage.removeItem(key));
    Object.keys(sessionStorage).filter(key => key.includes("presentation-demo-v1")).forEach(key => sessionStorage.removeItem(key));
    sessionStorage.removeItem(KEY);
    window.location.reload();
  }
  return createPortal(<>
    <div ref={barRef} className="demo-chrome demo-bar"><strong>ДЕМО</strong><span>Вымышленные данные · без сервера и уведомлений</span><button onClick={() => progress.active ? setProgress(value => ({ ...value, active: false })) : setProgress(value => ({ ...value, active: true }))}>{progress.active ? "Пропустить обучение" : "Продолжить обучение"}</button><button onClick={restart}>Повторить обучение</button><button onClick={reset}>Сбросить демоданные</button></div>
    {progress.active && <>
      {rect && <div aria-hidden="true" className="demo-highlight" style={{ left: rect.left - 4, top: rect.top - 4, width: rect.width + 8, height: rect.height + 8 }} />}
      <aside className={`demo-chrome demo-coach demo-coach--${side} demo-coach--${dock}${compact ? " is-compact" : ""}`} aria-label="Пошаговое обучение">
        <div className="demo-coach-tools"><small>{step.chapter} · {progress.index + 1}/{STEPS.length}</small><button aria-label="Переместить подсказку" onClick={() => setSide(value => value === "left" ? "right" : "left")}>⇄</button><button aria-label={compact ? "Развернуть подсказку" : "Свернуть подсказку"} onClick={() => setCompact(value => !value)}>{compact ? "+" : "−"}</button></div>
        <progress aria-label="Прогресс обучения" value={progress.index} max={STEPS.length - 1} />
        <h2 aria-live="polite">{step.title}</h2>
        {!compact && <><p>{step.text}</p>{!step.manual && !rect && <p className="demo-hint">Элемент пока не виден. Закройте лишнюю карточку или откройте экран шага, затем выполните задание.</p>}
          <div className="demo-coach-actions">{step.manual ? <button className="demo-primary" onClick={advance}>{progress.index === 0 ? "Начать" : "Завершить"}</button> : <><button onClick={recover}>Открыть экран шага</button><button onClick={advance}>Пропустить шаг</button></>}</div>
        </>}
      </aside>
    </>}
  </>, document.body);
}

