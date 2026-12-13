import { knowledgeSpace, isSourceUrl } from "../knowledge";
import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icons";
import { createPortal } from "react-dom";
import { request } from "../api/client";
import { pendingForSession, outgoingMessage } from "./supportPending";
import "./SupportWorkspace.css";

const STATUS = { open: "Новая", in_progress: "В работе", resolved: "Решена" };
<<<<<<< HEAD
const STATUS_META = {
  open: { label: "Новая", cls: "tk-pill--new" },
  in_progress: { label: "В работе", cls: "tk-pill--wip" },
  resolved: { label: "Решена", cls: "tk-pill--done" },
};
const TICKET_SECTIONS = [
  { title: "Проблема", keys: ["problem", "environment", "impact"], tone: "" },
  { title: "Уже известные данные", keys: ["paper_facts", "diagnostic_facts", "receipt_facts", "performed_checks", "completed_procedures", "attempts", "check_result", "observations"], tone: "" },
  { title: "Гипотезы и что нужно уточнить", keys: ["hypotheses", "unknowns"], tone: "tk-card--warn" },
  { title: "Обновления и дополнения", keys: ["problem_changes", "fact_changes", "additional_context"], tone: "" },
];
=======
const MAX_PHOTOS = 3;
const MAX_PHOTO_BYTES = 2 * 1024 * 1024;
const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
>>>>>>> origin/main
const LABELS = { paper_facts: "Условия работы с бумагой", diagnostic_facts: "Уточнённые данные", problem_changes: "Изменения проблемы", performed_checks: "Выполненные проверки", receipt_facts: "Факты о кассе", completed_procedures: "Пройденные процедуры", problem: "Проблема", environment: "Окружение", impact: "Влияние", attempts: "Проверки", check_result: "Результат проверки", hypotheses: "Гипотезы — не подтверждены", unknowns: "Нужно уточнить", additional_context: "Дополнение", observations: "Ответы на вопросы", fact_changes: "Уточнения фактов", resolution: "Результат" };

function readStorage(key) {
  try { return JSON.parse(localStorage.getItem(key)); } catch { return null; }
}

function writeStorage(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch {}
}

function encodePhoto(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",", 2)[1]);
    reader.onerror = () => reject(new Error("Не удалось прочитать фото. Выберите его заново."));
    reader.readAsDataURL(file);
  });
}

function Sources({ sources = [] }) {
  return <ul className="support-sources">{sources.filter(source => isSourceUrl(source.url)).map((source, index) => <li key={index}><a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>{source.quote && <blockquote>{source.quote}</blockquote>}</li>)}</ul>;
}

export function ReplyText({ text }) {
  const sources = [];
  return <div className="support-reply">{text.split("\n").filter(line => line.trim()).map((line, index) => {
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

function TicketPill({ status }) {
  const meta = STATUS_META[status] || { label: STATUS[status] || status, cls: "tk-pill--new" };
  return <span className={`tk-pill ${meta.cls}`}>{meta.label}</span>;
}

function TicketSections({ details = {} }) {
  const sections = TICKET_SECTIONS
    .map(section => ({ ...section, rows: section.keys.filter(key => details[key] != null && details[key] !== "" && !(Array.isArray(details[key]) && details[key].length === 0)) }))
    .filter(section => section.rows.length > 0);
  if (!sections.length) return <article className="tk-card"><p className="tk-empty">Собранных данных пока нет — специалист уточнит детали в чате.</p></article>;
  return <>{sections.map(section => (
    <article className={`tk-card${section.tone ? ` ${section.tone}` : ""}`} key={section.title}>
      <h4>{section.title}</h4>
      <dl className="tk-rows">{section.rows.map(key => <div key={key}><dt>{LABELS[key] || key}</dt><dd><FactValue value={details[key]} /></dd></div>)}</dl>
    </article>
  ))}</>;
}

function FactValue({ value }) {
  if (value == null) return "Неизвестно";
  if (typeof value === "boolean") return value ? "Да" : "Нет";
  if (typeof value !== "object") return String(value);
  if (Array.isArray(value)) return <ul>{value.map((entry, index) => <li key={index}><FactValue value={entry} /></li>)}</ul>;
  const labels = { selected_answer: "Понятый ответ", previous: "Раньше", current: "Теперь", value: "Новое значение", invalidated: "Нужно уточнить заново", previous_facts: "Прежние условия бумаги", previous_diagnostic_facts: "Прежние данные", instruction: "Инструкция", result: "Результат", sources: "Источники", title: "Документ", url: "Ссылка", model: "Модель", symptom: "Симптом", paper_present: "Рулон установлен", paper_width_mm: "Ширина ленты, мм", layout: "Расположение", error_text: "Сообщение устройства", error_status: "Наличие ошибки", problem_resolved: "Проблема решена", cover_opens: "Крышка открывается", suitable_roll_available: "Есть подходящий рулон", question: "Вопрос", answer: "Ответ", field: "Факт", before: "Раньше", after: "Теперь", text: "Сообщение пользователя", reason: "Причина изменения" };
  return <dl>{Object.entries(value).map(([key, entry]) => <div key={key}><dt>{labels[key] || key}</dt><dd><FactValue value={entry} /></dd></div>)}</dl>;
}

export default function SupportWorkspace({
  user,
  onClose,
  embedded = false,
  mainScreen = false,
  actionsRef = null,
  onStateChange = null,
  onBusy,
  initialView = "diagnosis",
}) {
  const storageKey = `support-session-${knowledgeSpace}-${user.id}`;
  const pendingKey = `support-pending-${knowledgeSpace}-${user.id}`;
  const panelRef = useRef(null);
  const latestReply = useRef(null);
  const sendingRef = useRef(false);
  const [session, setSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [choices, setChoices] = useState([]);
  const [phase, setPhase] = useState("collect");
  const [input, setInput] = useState("");
  const [photos, setPhotos] = useState([]);
  const photoPicker = useRef(null);
  const [pendingSend, setPendingSend] = useState(null);
  const menuRef = useRef(null);
  const menuSummary = useRef(null);
  const [view, setView] = useState(embedded ? "queue" : initialView);
  const [searchEscalations, setSearchEscalations] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState("");
  const [hasNext, setHasNext] = useState(false);
  const [detail, setDetail] = useState(null);
  const [edit, setEdit] = useState({ status: "open", resolution: "", comment: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const staff = ["admin", "it"].includes(user.role);
  const [selectedSearchEsc, setSelectedSearchEsc] = useState(null);
  const inline = embedded || mainScreen;

  useEffect(() => { onBusy?.(busy); }, [busy, onBusy]);

    useEffect(() => {
    const canAct = view === "diagnosis" && !["cancelled", "resolved", "ticket_created"].includes(phase) && !pendingSend && Boolean(session);
    onStateChange?.({
      busy,
      canEscalate: canAct && phase !== "confirm",
      canCancel: canAct,
    });
  }, [view, phase, pendingSend, session, busy, onStateChange]);

  useEffect(() => {
    if (!actionsRef) return;
    actionsRef.current = {
      openMine: () => run(async () => {
        setSelectedSearchEsc(null);
        setDetail(null);
        await loadTickets("mine", 0, "");
      }),
      escalate: () => send("передать специалисту"),
      cancel: () => send("отмена"),
      newSession: () => {
        setSelectedSearchEsc(null);
        setDetail(null);
        setView("diagnosis");
        newSession();
      },
      openTicket: (ticket) => run(async () => {
        if (ticket.source === "search") {
          setDetail(null);
          setSelectedSearchEsc(ticket);
          setView("mine");
        } else {
          setSelectedSearchEsc(null);
          setView("mine");
          await openTicket(ticket.id);
        }
      }),
    };
  });

  async function run(action) {
    if (sendingRef.current) return;
    sendingRef.current = true; setBusy(true); setError("");
    try { await action(); } catch (err) { setError(err.userMessage || err.message); }
    finally { sendingRef.current = false; setBusy(false); }
  }

  function restore(data) {
    setSession(data.id);
    setChoices(data.choices || []);
    setPhase(data.ticket_id ? "ticket_created" : data.state?._phase || "collect");
    setMessages(data.history?.length ? data.history : [{ role: "assistant", content: data.answer || "Опишите неисправность и текст ошибки. Не отправляйте пароли и коды подтверждения." }]);
  }

  useEffect(() => {
    latestReply.current?.scrollIntoView({ block: "start" });
  }, [messages, view]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setBusy(true);
    (async () => {
      if (embedded) {
        const data = await request("/support/tickets?queue=true&offset=0&limit=21", { signal: controller.signal });
        if (active) { setTickets(data.slice(0, 20)); setHasNext(data.length > 20); }
        return;
      }
      if (initialView === "mine") {
        const [tData, eData] = await Promise.all([
          request("/support/tickets?queue=false&offset=0&limit=21", { signal: controller.signal }),
          request("/conversations/my-escalations", { signal: controller.signal }),
        ]);
        if (active) {
          setTickets(tData.slice(0, 20));
          setHasNext(tData.length > 20);
          setSearchEscalations(eData);
        }
        return;
      }
      const saved = readStorage(storageKey) || localStorage.getItem(storageKey);
      let data;
      if (saved) {
        try { data = await request(`/support/sessions/${saved}`, { signal: controller.signal }); }
        catch (err) { if (err.status !== 404) throw err; }
      }
      if (!data) data = await request("/support/sessions", { method: "POST", signal: controller.signal });
      if (!active) return;
      restore(data); writeStorage(storageKey, data.id);
      const pending = readStorage(pendingKey);
      const remaining = pendingForSession(pending, data);
      if (remaining?.photoCount && !data.ticket_id) {
        writeStorage(pendingKey, null);
        if (remaining.action === "send_with_details") setInput(remaining.message);
        setError("Отправка фото не подтверждена. Прикрепите их снова.");
      } else {
        setPendingSend(data.ticket_id ? null : remaining);
      }
      if (pending?.session === data.id && !remaining) writeStorage(pendingKey, null);
    })().catch(err => { if (active) setError(err.userMessage || err.message); }).finally(() => { if (active) setBusy(false); });
    return () => { active = false; controller.abort(); };
  }, [user.id, embedded]);

  useEffect(() => {
    if (inline) return;
    const previous = document.activeElement;
    const shell = document.querySelector(".app-shell");
    const wasInert = shell?.inert;
    if (shell) shell.inert = true;
    panelRef.current?.focus();
    return () => {
      if (shell) shell.inert = wasInert;
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, [inline]);

  function trapFocus(event) {
    if (event.key === "Escape" && menuRef.current?.open) {
      menuRef.current.open = false;
      menuSummary.current.focus();
      return;
    }
    if (event.key === "Escape" && !busy) { onClose(); return; }
    if (event.key !== "Tab") return;
    const items = [...panelRef.current.querySelectorAll('button:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, a[href]')].filter(item => item.getClientRects().length);
    const first = items[0]; const last = items[items.length - 1];
    if (!first) { event.preventDefault(); return; }
    if (event.shiftKey && (document.activeElement === first || document.activeElement === panelRef.current)) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && (document.activeElement === last || document.activeElement === panelRef.current)) { event.preventDefault(); first.focus(); }
  }

  function selectPhotos(event) {
    const selected = Array.from(event.target.files);
    event.target.value = "";
    if (!selected.length) return;
    if (photos.length + selected.length > MAX_PHOTOS) {
      setError("Можно прикрепить до трёх фото.");
    } else if (selected.some(file => !PHOTO_TYPES.includes(file.type) || !file.size || file.size > MAX_PHOTO_BYTES)) {
      setError("Выберите фото JPEG, PNG или WebP размером до 2 МБ каждое.");
    } else {
      setPhotos([...photos, ...selected]);
      setError("");
    }
  }

  async function send(text, choiceId = null, action = null) {
    const message = text.trim();
    if (!message || !session || busy) return;
    await run(async () => {
      const outgoing = outgoingMessage(pendingSend, session, message, choiceId);
      if (!pendingSend) {
        outgoing.action = action;
        if (action && photos.length) outgoing.files = photos;
      }
      const requestId = outgoing.id;
      const { files = [], ...pendingMetadata } = outgoing;
      writeStorage(pendingKey, { ...pendingMetadata, photoCount: files.length });
      setPendingSend(outgoing);
      const clearPending = () => {
        if (readStorage(pendingKey)?.id === requestId) writeStorage(pendingKey, null);
        setPendingSend(null);
      };
      try {
        const encoded = await Promise.all(files.map(encodePhoto));
        const reply = await request(`/support/sessions/${session}/messages`, {
          method: "POST",
          body: JSON.stringify({
            message: outgoing.message,
            request_id: requestId,
            choice_id: outgoing.choiceId,
            action: outgoing.action || null,
            ...(encoded.length ? { photos: encoded } : {}),
          }),
          signal: AbortSignal.timeout(65000),
        });
        setMessages(previous => [...previous, { role: "user", content: outgoing.message }, { role: "assistant", content: reply.answer }]);
        setChoices(reply.choices);
        setPhase(reply.phase);
        if (reply.phase !== "confirm") setPhotos([]);
        setInput(""); clearPending();
      } catch (err) {
        if (err.status === 409) { restore(await request(`/support/sessions/${session}`)); clearPending(); }
        if (files.length && [413, 422].includes(err.status)) {
          clearPending();
          throw new Error("Сервер отклонил фото. Проверьте формат и размер или выберите другое фото.");
        }
        throw err;
      }
    });
  }

  async function loadTickets(nextView = view, nextPage = page, nextFilter = filter) {
    const params = new URLSearchParams({ queue: String(nextView === "queue"), offset: String(nextPage * 20), limit: "21" });
    if (nextFilter) params.set("status", nextFilter);
    const data = await request(`/support/tickets?${params}`);
    setTickets(data.slice(0, 20)); setHasNext(data.length > 20);
    setView(nextView); setPage(nextPage); setFilter(nextFilter);
    if (nextView === "mine") {
      const esc = await request("/conversations/my-escalations");
      setSearchEscalations(esc);
    }
  }

  async function openTicket(id) {
    const data = await request(`/support/tickets/${id}`);
    setDetail(data); setEdit({ status: data.status, resolution: data.resolution, comment: "" });
  }

  function newSession() {
    return run(async () => {
      const data = await request("/support/sessions", { method: "POST" });
      restore(data);
      writeStorage(storageKey, data.id);
      writeStorage(pendingKey, null);
      setPendingSend(null);
      setInput("");
      setPhotos([]);
    });
  }

  function closeMenu() {
    menuRef.current.open = false;
    menuSummary.current.focus();
  }

  const terminal = ["cancelled", "resolved", "ticket_created"].includes(phase);
  const diagnosing = view === "diagnosis";
  const confirming = phase === "confirm";
  const choosingModel = phase === "collect" && messages.length === 1 && choices.length > 0;
  const title = diagnosing ? "Техподдержка" : view === "mine" ? "Мои заявки" : "Панель специалиста";
    const panel = <section className={`support-panel${embedded ? " support-panel--embedded" : ""}${mainScreen ? " support-panel--main" : ""}`} role={inline ? "region" : "dialog"} aria-modal={inline ? undefined : true} aria-labelledby="support-title" ref={panelRef} tabIndex={-1} onKeyDown={inline ? undefined : trapFocus}>
      {!mainScreen && (
        <header className="support-header">
          <span className="assistant-avatar"><Icon name={diagnosing ? "chat" : "file"} size={18} /></span>
          <h2 id="support-title">{embedded ? "Заявки диагностики" : title}</h2>
          {!embedded && !diagnosing && <button type="button" disabled={busy} onClick={() => { setView("diagnosis"); setDetail(null); }}>В чат</button>}
          {!embedded && (diagnosing || staff || view !== "mine") && <details className="support-menu" ref={menuRef} onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false; }}>
            <summary aria-label="Ещё" title="Ещё" ref={menuSummary}><Icon name="menu" /></summary>
            <div className="support-menu-items" onClick={closeMenu}>
              {view !== "mine" && <button disabled={busy} onClick={() => run(async () => { await loadTickets("mine", 0, ""); setDetail(null); })}>Мои заявки</button>}
              {staff && view !== "queue" && <button disabled={busy} onClick={() => run(async () => { await loadTickets("queue", 0, ""); setDetail(null); })}>Панель специалиста</button>}
              {diagnosing && !terminal && !pendingSend && <>
                {!confirming && <button disabled={busy || !session} onClick={() => send("передать специалисту")}>Нужен специалист</button>}
                <button disabled={busy || !session} onClick={() => send("отмена")}>Отменить обращение</button>
              </>}
              {diagnosing && !terminal && <button disabled={busy || !!pendingSend} onClick={newSession}>Новое обращение</button>}
            </div>
          </details>}
          {!embedded && <button className="support-icon-button" type="button" aria-label="Закрыть" title="Закрыть" disabled={busy} onClick={onClose}>×</button>}
        </header>
      )}  
      {error && <p className="support-error" role="alert">{error}</p>}
      {diagnosing ? <>
        <div className={choosingModel ? "support-thread support-thread--start" : "support-thread"}>
          <div className="support-conversation" role="log" aria-label="Диалог с поддержкой">{messages.map((message, index) => (
            <article ref={index === messages.length - 1 ? latestReply : null} key={index} className={`support-message support-message--${message.role}`} aria-label={message.role === "user" ? "Вы" : "Поддержка"}>
              {message.role === "user" ? <p>{message.content}</p> : <ReplyText text={message.content} />}
            </article>
          ))}</div>
          {!terminal && choices.length > 0 && <div className="support-choices" role="group" aria-label="Варианты ответа">{choices.map(choice => (
            <button type="button" key={choice.id} disabled={busy || !!pendingSend} onClick={() => send(choice.label, choice.id)}>{choice.label}</button>
          ))}</div>}
          {busy && <p className="support-progress" role="status">Обрабатываем запрос…</p>}
        </div>
        <footer className="support-footer">
          {pendingSend && !busy ? <div role="status"><p>Отправка не подтверждена: {pendingSend.message}</p><button type="button" onClick={() => send(pendingSend.message, pendingSend.choiceId, pendingSend.action)}>Повторить отправку</button></div>
          : terminal ? <button className="support-primary" type="button" disabled={busy} onClick={newSession}>Новое обращение</button>
          : <><form className="support-composer" onSubmit={event => {
            event.preventDefault();
            if (confirming && !input.trim()) send(photos.length ? "Отправить фото" : "Отправить без дополнения", null, "send_without_details");
            else send(input, null, confirming ? "send_with_details" : null);
          }}>
            <textarea id="support-message" rows={1} aria-label={confirming ? "Дополнение для специалиста" : "Ваш ответ"} maxLength={4000} disabled={busy || !session} value={input} onChange={event => setInput(event.target.value)}
              onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form.requestSubmit(); } }}
              placeholder={confirming ? "Дополнение для специалиста (необязательно)" : "Напишите ответ…"} />
            {confirming && <>
              <input ref={photoPicker} type="file" accept={PHOTO_TYPES.join(",")} multiple hidden onChange={selectPhotos} />
              <button className="support-photo-button" type="button" disabled={busy || !session || photos.length >= MAX_PHOTOS} onClick={() => photoPicker.current?.click()} title="До трёх фото по 2 МБ">
                Прикрепить фото
              </button>
            </>}
            {confirming ? <button className="support-primary" disabled={busy || !session}>{input.trim() || photos.length ? "Отправить заявку" : "Отправить без дополнения"}</button>
            : <button className="support-send" aria-label="Отправить" title="Отправить" disabled={busy || !session || !input.trim()}><Icon name="send" size={18} /></button>}
          </form>
          {confirming && photos.length > 0 && <ul className="support-photo-draft" aria-label="Прикреплённые фото">
            {photos.map((file, index) => <li key={index}>
              <span>{file.name}</span>
              <button type="button" disabled={busy} aria-label={`Убрать ${file.name}`} onClick={() => setPhotos(photos.filter((_, position) => position !== index))}>×</button>
            </li>)}
          </ul>}</>}
        </footer>
      </> : <div className="support-ticket-view">{busy && <p role="status">Загрузка…</p>}{selectedSearchEsc ? <>
        <button type="button" className="tk-back" onClick={() => { setSelectedSearchEsc(null); setView("diagnosis"); }}>← К списку заявок</button>
        <article className="tk-card tk-card--head">
          <div className="tk-head-row">
            <span className={`tk-pill ${["resolved", "closed"].includes(selectedSearchEsc.work_status) ? "tk-pill--done" : selectedSearchEsc.work_status === "in_progress" ? "tk-pill--wip" : "tk-pill--new"}`}>{["resolved", "closed"].includes(selectedSearchEsc.work_status) ? "Решено" : selectedSearchEsc.work_status === "in_progress" ? "В работе" : "Ожидает ответа"}</span>
            <code className="tk-id">№ {selectedSearchEsc.number}</code>
            <time className="tk-date">{new Date(selectedSearchEsc.created_at).toLocaleString()}</time>
          </div>
          <h3 className="tk-problem">{selectedSearchEsc.question || selectedSearchEsc.title}</h3>
          {selectedSearchEsc.resolution
            ? <div className="tk-answer"><h4>Ответ специалиста</h4><p>{selectedSearchEsc.resolution}</p></div>
            : <p className="tk-empty">Специалист рассмотрит обращение и добавит ответ здесь.</p>}
        </article>
      </> : detail ? <>
<<<<<<< HEAD
        <button type="button" className="tk-back" disabled={busy} onClick={() => setDetail(null)}>← К списку заявок</button>
        <article className="tk-card tk-card--head">
          <div className="tk-head-row">
            <TicketPill status={detail.status} />
            <code className="tk-id">№ {String(detail.id).slice(0, 8)}</code>
            <time className="tk-date">{new Date(detail.created_at).toLocaleString()}</time>
          </div>
          <h3 className="tk-problem">{detail.details?.problem || "Обращение в техподдержку"}</h3>
          <p className="tk-assignee">{detail.assigned_to ? <>Исполнитель: <strong>{detail.assigned_to}</strong></> : "Исполнитель не назначен — возьмите заявку в работу."}</p>
        </article>
        <TicketSections details={detail.details} />
        {detail.details?.sources?.length > 0 && <details className="tk-card"><summary>Документы-источники · {detail.details.sources.length}</summary><Sources sources={detail.details.sources} /></details>}
        {detail.resolution && <article className="tk-card tk-card--done"><h4>Решение</h4><p className="tk-resolution-text">{detail.resolution}</p></article>}
        {staff && <form className="tk-card tk-staff-form" onSubmit={event => { event.preventDefault(); run(async () => { await request(`/support/tickets/${detail.id}`, { method: "PATCH", body: JSON.stringify({ ...edit, version: detail.version, assign_to_me: true }) }); await openTicket(detail.id); await loadTickets(); }); }}>
          <h4>Ваш ответ пользователю</h4>
          <div className="tk-seg" role="radiogroup" aria-label="Статус заявки">
            {Object.entries(STATUS_META).map(([value, meta]) => (
              <label className={`tk-seg-item${edit.status === value ? " is-active" : ""}`} key={value}>
                <input type="radio" name="tk-status" value={value} checked={edit.status === value} disabled={busy} onChange={event => setEdit({ ...edit, status: event.target.value })} />
                {meta.label}
              </label>
            ))}
          </div>
          <label htmlFor="support-resolution">Решение{edit.status === "resolved" ? " (обязательно)" : " — что помогло решить проблему"}</label>
          <textarea id="support-resolution" maxLength={4000} required={edit.status === "resolved"} placeholder="Например: заменили рулон, лента встала ровно…" value={edit.resolution} onChange={event => setEdit({ ...edit, resolution: event.target.value })} />
          <label htmlFor="support-comment">Комментарий для пользователя</label>
          <textarea id="support-comment" maxLength={2000} placeholder="Виден пользователю в его заявке" value={edit.comment} onChange={event => setEdit({ ...edit, comment: event.target.value })} />
          <div className="tk-form-actions">
            <button className="support-primary" disabled={busy}>Сохранить и взять в работу</button>
            <button type="button" disabled={busy} onClick={() => run(() => openTicket(detail.id))}>Обновить данные</button>
          </div>
=======
        <button type="button" disabled={busy} onClick={() => setDetail(null)}>← К списку</button>
        <h3>Заявка {detail.id}</h3><p>{STATUS[detail.status]} · {new Date(detail.created_at).toLocaleString()} · Исполнитель: {detail.assigned_to || "не назначен"}</p>
        <dl className="support-facts">{Object.entries(detail.details).filter(([key]) => key in LABELS).map(([key, value]) => <div key={key}><dt>{LABELS[key] || key}</dt><dd><FactValue value={value} /></dd></div>)}</dl>
        <Sources sources={detail.details.sources} />
        {detail.photos?.length > 0 && <section aria-label="Фото к заявке">
          <h4>Фото к заявке</h4>
          <div className="support-ticket-photos">
            {detail.photos.map((photo, index) => {
              const url = `/api/v1/support/tickets/${detail.id}/photos/${photo.id}`;
              return <a key={photo.id} href={url} target="_blank" rel="noreferrer">
                <img src={url} alt={`Фото ${index + 1} к заявке`} loading="lazy" />
              </a>;
            })}
          </div>
        </section>}
        {detail.resolution && <p className="support-resolution"><strong>Решение:</strong> {detail.resolution}</p>}
        {staff && <form onSubmit={event => { event.preventDefault(); run(async () => { await request(`/support/tickets/${detail.id}`, { method: "PATCH", body: JSON.stringify({ ...edit, version: detail.version, assign_to_me: true }) }); await openTicket(detail.id); await loadTickets(); }); }}>
          <label htmlFor="support-ticket-status">Статус</label><select id="support-ticket-status" disabled={busy} value={edit.status} onChange={event => setEdit({ ...edit, status: event.target.value })}>{Object.entries(STATUS).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select>
          <label htmlFor="support-resolution">Решение (обязательно для закрытия)</label><textarea id="support-resolution" maxLength={4000} required={edit.status === "resolved"} value={edit.resolution} onChange={event => setEdit({ ...edit, resolution: event.target.value })} />
          <label htmlFor="support-comment">Комментарий, видимый автору заявки</label><textarea id="support-comment" maxLength={2000} value={edit.comment} onChange={event => setEdit({ ...edit, comment: event.target.value })} />
          <button className="support-primary" disabled={busy}>Сохранить и назначить на себя</button><button type="button" disabled={busy} onClick={() => run(() => openTicket(detail.id))}>Обновить карточку</button>
>>>>>>> origin/main
        </form>}
        {detail.history?.length > 0 && <details className="tk-card"><summary>Диалог диагностики · {detail.history.length} сообщ.</summary>
          <div className="support-conversation tk-transcript">{detail.history.map((message, index) => (
            <article key={index} className={`support-message support-message--${message.role}`}>{message.role === "user" ? <p>{message.content}</p> : <ReplyText text={message.content} />}</article>
          ))}</div>
        </details>}
        {detail.events?.length > 0 && <details className="tk-card" open><summary>История изменений · {detail.events.length}</summary>
          <ol className="tk-timeline">{detail.events.map(event => (
            <li key={event.id}>
              <time>{new Date(event.created_at).toLocaleString()}</time>
              <div>
                {event.payload?.status ? <TicketPill status={event.payload.status} /> : <span className="tk-pill tk-pill--new">Заявка создана</span>}
                {(event.payload?.comment || event.payload?.resolution) && <p>{event.payload.comment || event.payload.resolution}</p>}
              </div>
            </li>
          ))}</ol>
        </details>}
          </> : <>
      <div className="support-list-tools">
        {mainScreen && (
          <button type="button" disabled={busy} onClick={() => setView("diagnosis")}>
            ← Назад к Техподдержке
          </button>
        )}
        <label>Статус <select disabled={busy} value={filter} onChange={event => run(() => loadTickets(view, 0, event.target.value))}><option value="">Все</option>{Object.entries(STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <button disabled={busy} onClick={() => run(() => loadTickets())}>Обновить</button>
      </div>
        {!tickets.length && <p>Заявок пока нет.</p>}
        {tickets.map(ticket => <button className="support-ticket-card tk-row" key={ticket.id} disabled={busy} onClick={() => run(() => openTicket(ticket.id))}>
          <span className="tk-row-top"><TicketPill status={ticket.status} /><time className="tk-date">{new Date(ticket.created_at).toLocaleString()}</time></span>
          <strong>{ticket.details?.problem || "Обращение в поддержку"}</strong>
          <small>№ {String(ticket.id).slice(0, 8)} · {ticket.assigned_to ? `исполнитель: ${ticket.assigned_to}` : "не назначен"}</small>
        </button>)}
        {view === "mine" && searchEscalations.length > 0 && <>
          <h4 style={{ margin: "20px 0 8px" }}>Обращения из поиска</h4>
          {searchEscalations.map(item => (
            <div className="support-ticket-card tk-row" key={item.id}>
              <span className="tk-row-top"><span className={`tk-pill ${["resolved", "closed"].includes(item.work_status) ? "tk-pill--done" : item.work_status === "in_progress" ? "tk-pill--wip" : "tk-pill--new"}`}>{["resolved", "closed"].includes(item.work_status) ? "Решено" : item.work_status === "in_progress" ? "В работе" : "Ожидает ответа"}</span><time className="tk-date">{new Date(item.created_at).toLocaleString()}</time></span>
              <strong>{item.question}</strong>
              {item.resolution ? <p className="tk-answer-inline">💬 {item.resolution}</p> : <small>Специалист скоро ответит</small>}
            </div>
          ))}
        </>}        
        <div className="support-actions"><button disabled={busy || page === 0} onClick={() => run(() => loadTickets(view, page - 1))}>Назад</button><span>Страница {page + 1}</span><button disabled={busy || !hasNext} onClick={() => run(() => loadTickets(view, page + 1))}>Далее</button></div>
      </>}</div>}
    </section>;
  return inline ? panel : createPortal(<div className="support-backdrop">{panel}</div>, document.body);
}
