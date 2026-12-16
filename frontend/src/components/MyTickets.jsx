import { useEffect, useRef, useState } from "react";
import { knowledgeSpace } from "../knowledge";
import { getMyEscalations } from "../api/client";

const STATUS = {
  new: "Новая",
  in_progress: "В работе",
  resolved: "Решена",
  closed: "Закрыта",
};

function isDone(ticket) {
  return ["resolved", "closed"].includes(ticket.work_status);
}

function hasAnswer(ticket) {
  return isDone(ticket) && ticket.resolution?.trim();
}

export function useMyTickets(user) {
  const [tickets, setTickets] = useState(null);
  const [ticketsError, setTicketsError] = useState(false);
  const seenKey = `ai-search-seen-replies:${knowledgeSpace}:${user?.id}`;
  const [seen, setSeen] = useState(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem(seenKey) || "[]"));
    } catch {
      return new Set();
    }
  });
  const unread = (tickets || []).filter((ticket) => hasAnswer(ticket) && !seen.has(ticket.id));

  useEffect(() => {
    if (!user) return;
    try {
      localStorage.setItem(seenKey, JSON.stringify([...seen]));
    } catch {
      // Reading a reply still works when browser storage is disabled.
    }
  }, [seenKey, seen, user]);
  const [revision, setRevision] = useState(0);


  useEffect(() => {
    if (!user) return;
    let active = true;
    let timer;
    async function load() {
      try {
        const items = await getMyEscalations();
        if (!active) return;
        setTickets(items);
        setTicketsError(false);
      } catch {
        if (active) setTicketsError(true);
      } finally {
        if (active) timer = setTimeout(load, 15000);
      }
    }
    load();
    return () => { active = false; clearTimeout(timer); };
  }, [user, revision]);

  return {
    tickets, ticketsError, unread,
    refreshTickets: () => setRevision((value) => value + 1),
    markRepliesSeen: (ids) => setSeen((current) => new Set([...current, ...ids])),
  };
}

export default function MyTickets({ tickets, error, unread, onRead, onRetry, onClose }) {
  const [filter, setFilter] = useState("all");
  const visible = tickets?.filter((ticket) =>
    filter === "all" || isDone(ticket) === (filter === "done")
  );
  const dialog = useRef(null);
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);

  useEffect(() => {
    const observer = new IntersectionObserver((entries) => {
      const ids = entries.filter((entry) => entry.isIntersecting).map((entry) => entry.target.dataset.unread);
      if (ids.length) onRead(ids);
    }, { root: dialog.current });
    dialog.current.querySelectorAll("[data-unread]").forEach((element) => observer.observe(element));
    return () => observer.disconnect();
  }, [tickets, filter, onRead]);

  const unreadIds = new Set(unread.map((item) => item.id));
  return (
    <dialog ref={dialog} className="my-tickets" aria-labelledby="tickets-title" onCancel={onClose}>
      <header>
        <h2 id="tickets-title">Мои заявки</h2>
        <button type="button" onClick={onClose} aria-label="Закрыть">×</button>
      </header>
      {error && <p role="alert">Не удалось обновить заявки. <button onClick={onRetry}>Повторить</button></p>}
      {!error && tickets === null && <p role="status">Загружаем заявки…</p>}
      {!error && tickets?.length === 0 && <p>Здесь появятся вопросы, переданные специалисту 1С.</p>}
      {!!tickets?.length && (
        <div className="ticket-filters" role="group" aria-label="Статус заявки">
          {[["all", "Все"], ["active", "Активные"], ["done", "Решённые"]].map(([key, label]) => (
            <button type="button" key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>
              {label}
            </button>
          ))}
        </div>
      )}
      {!!tickets?.length && !visible.length && <p role="status">Нет заявок с таким статусом.</p>}
      {visible?.map((ticket) => (
        <article key={ticket.id}>
          <div className="ticket-meta">
            <time dateTime={ticket.created_at}>{new Date(ticket.created_at).toLocaleString("ru-RU")}</time>
            <span>{STATUS[ticket.work_status]}</span>
          </div>
          <h3>{ticket.question}</h3>
          {hasAnswer(ticket) && (
            <div className="ticket-answer" data-unread={unreadIds.has(ticket.id) ? ticket.id : undefined}>
              <strong>Ответ специалиста</strong>
              <p>{ticket.resolution}</p>
            </div>
          )}
        </article>
      ))}
    </dialog>
  );
}
