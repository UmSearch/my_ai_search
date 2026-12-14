import { useEffect, useRef, useState } from "react";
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


export default function Sidebar({
  user,
  onLogin,
  onAdmin,
  onLogout,
  logoutBusy,
  logoutError,
  open,
  mobile = false,

  conversations,

  activeConversationId,

  onToggle,

  onSelectConversation,

  onDeleteConversation,

  onNewConversation,

  onOpenAbout,

  onOpenTickets,
  resolvedCount = 0,
  isKassir = false,
  kassirTickets = [],
  activeTicketId = null,
  staffTicketsCount = 0,
  kassirStatus = {},
  onSelectTicket,
  onKassirAction,
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef(null);

  useEffect(() => {
    if (!menuOpen) return;
    const close = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menuOpen]);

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

      {isKassir ? (
        <>
          <div className="kassir-sidebar-top" ref={menuRef}>
            <button type="button" className="sidebar-brand" onClick={onOpenAbout} title="О проекте">
              <img src="/logo.png" alt="Умный поиск" />
              <div className="sidebar-brand__text">
                <strong>Умный поиск</strong>
                <span>Поддержка касс</span>
              </div>
            </button>
            <button
              type="button"
              className="kassir-menu-btn"
              aria-label="Меню обращений"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((v) => !v)}
            >
              •••
            </button>

            {menuOpen && (
              <div className="kassir-popover" role="menu">
                <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); onOpenTickets?.(); }}>
                  Мои заявки
                </button>
                <button
                  type="button"
                  role="menuitem"
                  disabled={kassirStatus.busy || !kassirStatus.canEscalate}
                  onClick={() => { setMenuOpen(false); onKassirAction?.("escalate"); }}
                >
                  Нужен специалист
                </button>
                <button
                  type="button"
                  role="menuitem"
                  disabled={kassirStatus.busy || !kassirStatus.canCancel}
                  onClick={() => { setMenuOpen(false); onKassirAction?.("cancel"); }}
                >
                  Отменить обращение
                </button>
                <button
                  type="button"
                  role="menuitem"
                  disabled={kassirStatus.busy}
                  onClick={() => { setMenuOpen(false); onKassirAction?.("newSession"); }}
                >
                  Новое обращение
                </button>
              </div>
            )}
          </div>

          <button type="button" className="kassir-all-btn" onClick={onOpenTickets}>
            <span>💬 Все обращения</span>
            <span className="kassir-all-btn__count">
              {resolvedCount > 0 && <span className="kassir-dot" />}
              {kassirTickets.length}
            </span>
          </button>

          <div className="kassir-ticket-list">
            {kassirTickets.length === 0 ? (
              <div className="conversation-list__empty">Обращений пока нет</div>
            ) : (
              kassirTickets.map((ticket) => {
                const active = ticket.id === activeTicketId;
                const badgeClass = ticket.isUnreadReply
                  ? "kassir-badge kassir-badge--reply"
                  : ticket.hasReply
                    ? "kassir-badge kassir-badge--done"
                    : ticket.status === "in_progress"
                      ? "kassir-badge kassir-badge--work"
                      : "kassir-badge kassir-badge--done";
                const badgeText = ticket.isUnreadReply
                  ? "Есть ответ"
                  : ticket.hasReply
                    ? "Решено"
                    : ticket.status === "in_progress"
                      ? "В работе"
                      : ticket.status === "resolved"
                        ? "Решено"
                        : "Новая";

                return (
                  <button
                    key={ticket.id}
                    type="button"
                    className={`kassir-ticket-card${active ? " is-active" : ""}`}
                    onClick={() => onSelectTicket?.(ticket)}
                  >
                    <div className="kassir-ticket-card__top">
                      <span className="kassir-ticket-card__num">
                        {ticket.isUnreadReply && <span className="kassir-dot" />}
                        № {ticket.number}
                      </span>
                      <span className={badgeClass}>{badgeText}</span>
                    </div>
                    <div className="kassir-ticket-card__title">{ticket.title}</div>
                    <div className="kassir-ticket-card__bottom">
                      <span>{ticket.model}</span>
                      <span>{formatRelativeTime(ticket.created_at)}</span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </>
      ) : (
        <>
          <button type="button" className="sidebar-brand" onClick={onOpenAbout} title="О проекте">
            <img src="/logo.png" alt="Умный поиск" />
            <div className="sidebar-brand__text">
              <strong>Умный поиск</strong>
              <span>AI Search</span>
            </div>
          </button>

          {["admin", "it"].includes(user?.role) && (
            <button
              type="button"
              className="kassir-all-btn"
              onClick={onAdmin}
              title={user.role === "it" ? "Открыть мои заявки" : "Администрирование"}
            >
              <span>{user.role === "it" ? "📋 Мои заявки" : "⚙ Администрирование"}</span>
              {staffTicketsCount > 0 && (
                <span className="kassir-all-btn__count">
                  <span className="kassir-dot" />
                  {staffTicketsCount}
                </span>
              )}
            </button>
          )}

          <div className="sidebar-heading">
            <h2>Диалоги</h2>
            <button type="button" className="new-chat-button" onClick={onNewConversation} title="Новый диалог">+</button>
          </div>

          <div className="conversation-list">
            {conversations.map((conversation) => {
              const active = conversation.id === activeConversationId;
              return (
                <div
                  key={conversation.id}
                  role="button"
                  tabIndex={0}
                  className={["conversation-item", active ? "is-active" : ""].join(" ")}
                  onClick={() => onSelectConversation(conversation.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault()
                      onSelectConversation(conversation.id)
                    }
                  }}
                >
                  <span className="conversation-item__marker" />
                  <div className="conversation-item__body">
                    <div className="conversation-item__top">
                      <strong>{conversation.title}</strong>
                      <span>{formatRelativeTime(conversation.updated_at)}</span>
                    </div>
                    <p>{conversation.preview || "Новый диалог"}</p>
                  </div>
                  {onDeleteConversation && (
                    <button
                      type="button"
                      className="conversation-item__delete"
                      title="Удалить диалог"
                      aria-label="Удалить диалог"
                      onClick={(e) => {
                        e.stopPropagation()
                        onDeleteConversation(conversation.id)
                      }}
                    >
                      ×
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}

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
