import { useEffect, useState } from "react";
import { searchHistory } from "../api/client";
import { ROLE_LABELS } from "./AuthScreen";

function formatRelativeTime(
  dateString
) {
  if (!dateString) {
    return "";
  }

  const diff =
    Date.now() -
    new Date(
      dateString
    ).getTime();

  const minutes =
    Math.floor(
      diff / 60000
    );

  if (minutes < 1) {
    return "сейчас";
  }

  if (minutes < 60) {
    return `${minutes} мин`;
  }

  const hours =
    Math.floor(
      minutes / 60
    );

  if (hours < 24) {
    return `${hours} ч`;
  }

  return `${Math.floor(
    hours / 24
  )} д`;
}


const SEARCH_PAGE_SIZE = 25;

function HistoryResults({ query, conversations, user, onSelect }) {
  const [result, setResult] = useState(null);
  const [offset, setOffset] = useState(0);
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setResult(null);
    setError(false);
    const timer = setTimeout(async () => {
      try {
        const ids = user ? [] : conversations.map((item) => item.id);
        const page = await searchHistory(query, ids, offset, SEARCH_PAGE_SIZE, controller.signal);
        if (!controller.signal.aborted) setResult(page);
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    }, 280);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, conversations, user, offset, retry]);

  if (error) return (
    <div className="history-status" role="alert">
      Не удалось выполнить поиск. <button onClick={() => setRetry((n) => n + 1)}>Повторить</button>
    </div>
  );
  if (!result) return <p className="history-status" role="status">Ищем в диалогах…</p>;
  const titles = new Map(conversations.map((item) => [item.id, item.title]));
  return (
    <>
      {!result.items.length && <p className="history-status" role="status">Совпадений нет</p>}
      {result.items.map((item) => {
        const start = item.excerpt.toLowerCase().indexOf(query.toLowerCase());
        const end = start + query.length;
        return (
          <button key={item.message_id} type="button" className="conversation-item history-hit"
            onClick={() => onSelect(item)}>
            <span className="conversation-item__marker" />
            <div className="conversation-item__body">
              <div className="conversation-item__top">
                <strong>{titles.get(item.conversation_id) || "Диалог"}</strong>
                <span>{formatRelativeTime(item.created_at)}</span>
              </div>
              <p>{item.role === "user" ? "Вы" : "Ассистент"} · {start < 0 ? item.excerpt : (
                <>{item.excerpt.slice(0, start)}<mark>{item.excerpt.slice(start, end)}</mark>{item.excerpt.slice(end)}</>
              )}</p>
            </div>
          </button>
        );
      })}
      {(offset > 0 || result.has_more) && (
        <div className="history-status">
          {offset > 0 && <button onClick={() => setOffset(Math.max(0, offset - SEARCH_PAGE_SIZE))}>Назад</button>}
          {result.has_more && <button onClick={() => setOffset(offset + result.items.length)}>Далее</button>}
        </div>
      )}
    </>
  );
}

export default function Sidebar({
  user,
  onLogin,
  onLogout,
  logoutBusy,
  logoutError,
  open,
  mobile = false,

  conversations,

  activeConversationId,

  onToggle,

  onSelectConversation,

  onNewConversation,
  onDeleteConversation,
  deletingId,
  deleteError,
  sendingByConversation,

  onOpenAbout,

  onOpenTickets,
  ticketCount = 0,
}) {
  const [search, setSearch] = useState("");
  const query = search.trim();
  return (
    <aside
      id="history-panel"
      role={mobile && open ? "dialog" : undefined}
      aria-modal={mobile && open ? true : undefined}
      aria-label="История диалогов"
      inert={mobile && !open ? true : undefined}
      className={[
        "sidebar",

        open
          ? "is-open"
          : "is-collapsed",
      ].join(" ")}
    >

      <button
        type="button"

        className="sidebar-toggle"
        aria-label={mobile ? "Закрыть историю" : "Переключить панель диалогов"}

        onClick={
          onToggle
        }

        title={
          open
            ? "Свернуть панель"
            : "Развернуть панель"
        }
      >
        {open
          ? "‹"
          : "›"}
      </button>

      <button type="button" className="sidebar-brand" onClick={onOpenAbout} title="О проекте">
        <img src="/logo.png" alt="Умный поиск" />
        <div className="sidebar-brand__text">
          <strong>Умный поиск</strong>
          <span>LAVR · 1С:ERP</span>
        </div>
      </button>

      {user && !mobile && (
        <button type="button" className="my-tickets-button" onClick={onOpenTickets} aria-label="Мои заявки">
          Мои заявки
          <span>{ticketCount}</span>
        </button>
      )}

      <div className="sidebar-heading">
        <h2>Диалоги</h2>
        <button type="button" className="new-chat-button" onClick={() => { setSearch(""); onNewConversation(); }} title="Новый диалог">+</button>
      </div>

      <input className="history-search" type="search" maxLength={200} aria-label="Поиск по диалогам"
        placeholder="Поиск по диалогам" value={search} onChange={(event) => setSearch(event.target.value)} />
      {deleteError && <p className="history-status" role="alert">{deleteError}</p>}
      <div className="conversation-list">
        {query ? (
          <HistoryResults key={query} query={query} user={user} conversations={conversations}
            onSelect={(item) => onSelectConversation(item.conversation_id, item)} />
        ) : conversations.map((conversation) => {
          const active = conversation.id === activeConversationId;
          return (
            <div className="conversation-entry" key={conversation.id}>
              <button
                type="button"
                className={["conversation-item", active ? "is-active" : ""].join(" ")}
                onClick={() => onSelectConversation(conversation.id)}
              >
                <span className="conversation-item__marker" />
                <div className="conversation-item__body">
                  <div className="conversation-item__top">
                    <strong>{conversation.title}</strong>
                    <span>{formatRelativeTime(conversation.updated_at)}</span>
                  </div>
                  <p>{conversation.preview || "Новый диалог"}</p>
                </div>
              </button>
              <button type="button" className="conversation-item__delete"
                title="Удалить диалог" aria-label={`Удалить диалог «${conversation.title}»`}
                disabled={!!deletingId || sendingByConversation[conversation.id]}
                onClick={() => onDeleteConversation(conversation)}>
                {deletingId === conversation.id ? "…" : "×"}
              </button>
            </div>
          );
        })}
      </div>

      <div className="sidebar-account">
        <div className="sidebar-account__identity">
          <span className="sidebar-account__avatar" aria-hidden="true">{user ? user.email.charAt(0).toUpperCase() : "○"}</span>
          <div className="sidebar-account__text">
            <strong title={user?.email}>{user?.email || "Гостевой доступ"}</strong>
            <span>{user ? ROLE_LABELS[user.role] || "Пользователь" : "Без регистрации"}</span>
          </div>
        </div>
        <button type="button" className="sidebar-account__action" disabled={logoutBusy} onClick={user ? onLogout : onLogin} title={user ? "Выйти из аккаунта" : "Войти в аккаунт"} aria-label={user ? "Выйти из аккаунта" : "Войти в аккаунт"}>
          {logoutBusy ? "…" : user ? "Выйти" : "Войти"}
        </button>
        {logoutError && <p className="sidebar-account__error" role="alert">{logoutError}</p>}
      </div>
    </aside>
  );
}
