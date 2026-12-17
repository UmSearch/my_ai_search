import { knowledgeSpace } from "./knowledge";
import {
  useEffect,
  useEffectEvent,
  useRef,
  useState,
} from "react";

import Sidebar from "./components/Sidebar";
import ChatArea from "./components/ChatArea";
import MyTickets, { useMyTickets } from "./components/MyTickets";

import {
  createConversation as createConversationRequest,
  getMessageHistory,
  getConversations,
  deleteConversation,
  rateAnswer,
  sendMessage as sendMessageRequest,
} from "./api/client";

import "./styles.css";

function loadJson(key, fallback) {
  try {
    const raw =
      localStorage.getItem(key);

    return raw
      ? JSON.parse(raw)
      : fallback;
  } catch {
    return fallback;
  }
}


function saveJson(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // A full browser cache should not prevent access to server history.
  }
}

function trimText(text, maxLength) {
  if (!text) {
    return "";
  }

  return text.length <= maxLength
    ? text
    : `${text.slice(0, maxLength)}…`;
}


function buildConversationTitle(text) {
  return (
    trimText(text.replace(/\s+/g, " ").trim(), 60) ||
    "Новый диалог"
  );
}


function buildConversationPreview(text) {
  return trimText(text, 64);
}


function mergeMessagesWithMeta(
  messages,
  meta
) {
  return messages.map(
    (message) => {
      const messageMeta =
        meta?.[message.id] || message.response_meta;

      return {
        ...message,
        status:
          messageMeta?.status ||
          null,

        sources:
          messageMeta?.sources ||
          [],

        illustrations: message.response_meta?.reply?.illustrations ?? [],

        confidence:
          messageMeta?.confidence ??
          null,
      };
    }
  );
}


export default function App({ user, onLogin, onLogout, logoutBusy, logoutError }) {
  const [ticketsOpen, setTicketsOpen] = useState(false);
  const { tickets, ticketsError, unread, refreshTickets, markRepliesSeen } = useMyTickets(user);

  function openTickets() {
    setMobilePanel(null);
    setTicketsOpen(true);
    refreshTickets();
  }

  const scope = `:${knowledgeSpace}${user ? `:user-${user.id}` : ""}`;
  const CONVERSATIONS_STORAGE_KEY = `ai-search-conversations-v4${scope}`;
  const ACTIVE_CONVERSATION_STORAGE_KEY = `ai-search-active-conversation-v4${scope}`;
  const META_STORAGE_KEY = `ai-search-message-meta-v4${scope}`;
  const [
    conversations,
    setConversations,
  ] = useState(() =>
    loadJson(
      CONVERSATIONS_STORAGE_KEY,
      []
    )
  );

  const [
    messageMetaStore,
    setMessageMetaStore,
  ] = useState(() =>
    loadJson(
      META_STORAGE_KEY,
      {}
    )
  );

  const [
    activeConversationId,
    setActiveConversationId,
  ] = useState(() =>
    loadJson(
      ACTIVE_CONVERSATION_STORAGE_KEY,
      null
    )
  );

  const [searchMatch, setSearchMatch] = useState(null);
  const [votes, setVotes] = useState({});
  const [messagesByConversation, setMessagesByConversation] = useState({});
  const [sendingByConversation, setSendingByConversation] = useState({});
  const [loadingByConversation, setLoadingByConversation] = useState({});
  const pendingRef = useRef(new Set());
  const historyVersions = useRef({});
  const outgoingRequests = useRef({});
  const creatingRef = useRef(false);
  const historyRevision = useRef(0);
  const [deletingId, setDeletingId] = useState(null);
  const [deleteError, setDeleteError] = useState("");
  const messageMetaRef = useRef(messageMetaStore);
  messageMetaRef.current = messageMetaStore;

  const messages = messagesByConversation[activeConversationId] || [];
  const sending = Boolean(sendingByConversation[activeConversationId]);
  const loadingMessages = Boolean(loadingByConversation[activeConversationId]);

  function updateMessages(conversationId, update) {
    setMessagesByConversation((current) => ({
      ...current,
      [conversationId]: typeof update === "function"
        ? update(current[conversationId] || [])
        : update,
    }));
  }

  const [isMobile, setIsMobile] = useState(() => window.matchMedia("(max-width: 900px)").matches);
  const [mobilePanel, setMobilePanel] = useState(null);
  const mobilePanelOpen = isMobile && mobilePanel !== null;

  useEffect(() => {
    const media = window.matchMedia("(max-width: 900px)");
    const update = () => {
      setIsMobile(media.matches);
      setMobilePanel(null);
    };
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!isMobile) return;
    const viewport = window.visualViewport;
    const update = () => {
      if (viewport && viewport.scale !== 1) return;
      document.documentElement.style.setProperty("--mobile-height", `${viewport?.height ?? window.innerHeight}px`);
      document.documentElement.style.setProperty("--mobile-top", `${viewport?.offsetTop ?? 0}px`);
    };
    update();
    viewport?.addEventListener("resize", update);
    viewport?.addEventListener("scroll", update);
    window.addEventListener("resize", update);
    return () => {
      viewport?.removeEventListener("resize", update);
      viewport?.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      document.documentElement.style.removeProperty("--mobile-height");
      document.documentElement.style.removeProperty("--mobile-top");
    };
  }, [isMobile]);

  useEffect(() => {
    if (!mobilePanelOpen) return;
    const previous = document.activeElement;
    const panel = document.getElementById("history-panel");
    const focusable = () => [...panel.querySelectorAll('button:not(:disabled), input:not(:disabled), a[href], [tabindex="0"]')]
      .filter((element) => element.getClientRects().length > 0);
    focusable()[0]?.focus();
    const handleKey = (event) => {
      if (event.key === "Escape") setMobilePanel(null);
      if (event.key !== "Tab") return;
      const items = focusable();
      const first = items[0];
      const last = items[items.length - 1];
      if (!first) { event.preventDefault(); return; }
      if (event.shiftKey && (document.activeElement === first || !panel.contains(document.activeElement))) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || !panel.contains(document.activeElement))) {
        event.preventDefault(); first.focus();
      }
    };
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("keydown", handleKey);
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, [mobilePanelOpen, mobilePanel]);

  // Левая панель
  const [
    sidebarOpen,
    setSidebarOpen,
  ] = useState(true);


  const [
    aboutOpen,
    setAboutOpen,
  ] = useState(false);

  useEffect(() => {
    saveJson(CONVERSATIONS_STORAGE_KEY, conversations);
  }, [conversations, CONVERSATIONS_STORAGE_KEY]);

  useEffect(() => {
    saveJson(META_STORAGE_KEY, messageMetaStore);
  }, [messageMetaStore, META_STORAGE_KEY]);

  useEffect(() => {
    saveJson(ACTIVE_CONVERSATION_STORAGE_KEY, activeConversationId);
  }, [activeConversationId, ACTIVE_CONVERSATION_STORAGE_KEY]);

  useEffect(() => {
    if (
      !activeConversationId &&
      conversations.length > 0
    ) {
      setActiveConversationId(
        conversations[0].id
      );
    }
  }, [
    activeConversationId,
    conversations,
  ]);


  useEffect(() => {
    if (!activeConversationId) {
      return;
    }

    loadConversationMessages(
      activeConversationId
    );
  }, [activeConversationId]);

  function forgetConversations(ids) {
    const withoutRemoved = (items) => {
      const next = { ...items };
      ids.forEach((id) => {
        delete next[id];
      });
      return next;
    };
    ids.forEach((id) => {
      historyVersions.current[id] = (historyVersions.current[id] || 0) + 1;
      delete outgoingRequests.current[id];
    });
    setMessagesByConversation(withoutRemoved);
    setMessageMetaStore(withoutRemoved);
    setLoadingByConversation(withoutRemoved);
    setActiveConversationId((current) => ids.includes(current) ? null : current);
    setSearchMatch((current) => ids.includes(current?.conversation_id) ? null : current);
  }

  const applyHistory = useEffectEvent((rows) => {
    const ids = new Set(rows.map((item) => item.id));
    const removed = conversations.filter((item) => !ids.has(item.id)).map((item) => item.id);
    if (removed.length) forgetConversations(removed);
    const next = rows.map((item) => ({
      ...item, empty: !item.last_message_id, preview: item.preview || "Задайте первый вопрос",
    }));
    if (JSON.stringify(conversations) !== JSON.stringify(next)) setConversations(next);

    const current = rows.find((item) => item.id === activeConversationId);
    if (current?.last_message_id && !loadingMessages && !outgoingRequests.current[current.id]
        && messages.at(-1)?.id !== current.last_message_id) {
      loadConversationMessages(current.id);
    }
  });

  useEffect(() => {
    if (!user?.id) return;
    const controller = new AbortController();
    let timer;
    async function sync() {
      const revision = historyRevision.current;
      try {
        const rows = await getConversations(controller.signal);
        // Ignore a stale poll if a new chat, send or deletion raced with it.
        if (!controller.signal.aborted && revision === historyRevision.current
            && !pendingRef.current.size && Array.isArray(rows)) applyHistory(rows);
      } catch {
        // Keep the local list available until the next successful poll.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(sync, 10000);
      }
    }
    sync();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [user?.id]);

  async function handleDeleteConversation(item) {
    if (deletingId || pendingRef.current.has(item.id)) return;
    if (!window.confirm(`Удалить «${item.title}» из истории? Переписка по заявкам сохранится для специалистов.`)) return;
    setDeletingId(item.id);
    setDeleteError("");
    try {
      await deleteConversation(item.id);
    } catch (error) {
      if (error.status !== 404) {
        setDeleteError("Не удалось удалить диалог. Попробуйте ещё раз.");
        return;
      }
    } finally {
      setDeletingId(null);
    }
    historyRevision.current++;
    setConversations((current) => current.filter((row) => row.id !== item.id));
    forgetConversations([item.id]);
  }

  function startConversation() {
    setMobilePanel(null);
    const empty = conversations.find((item) =>
      item.id !== deletingId && !pendingRef.current.has(item.id) &&
      (item.empty || (item.id === activeConversationId && !loadingMessages &&
        messagesByConversation[item.id]?.length === 0 && item.preview === "Задайте первый вопрос"))
    );
    if (empty) selectConversation(empty.id);
    else createConversation();
  }

  async function handleVote(message, helpful) {
    const { id, conversation_id: conversationId } = message;
    const status = (value) => setVotes((current) => ({ ...current, [id]: value }));
    status("saving");
    try {
      const saved = await rateAnswer(conversationId, id, helpful);
      updateMessages(conversationId, (messages) => messages.map((item) =>
        item.id === id ? { ...item, helpful: saved.helpful } : item
      ));
      status(null);
    } catch {
      status("error");
    }
  }

  function selectConversation(id, match = null) {
    if (match && !conversations.some((item) => item.id === id)) {
      setConversations((items) => [{
        id, title: buildConversationTitle(match.excerpt),
        preview: buildConversationPreview(match.excerpt), updated_at: match.created_at,
      }, ...items]);
    }
    if (match && activeConversationId === id && !messages.some((m) => m.id === match.message_id)) {
      loadConversationMessages(id);
    }
    if (match) historyRevision.current++;
    setSearchMatch(match ? { conversation_id: id, message_id: match.message_id } : null);
    setActiveConversationId(id);
    setMobilePanel(null);
  }

  async function createConversation() {
    if (creatingRef.current) return null;
    creatingRef.current = true;
    try {
      const data =
        await createConversationRequest();

      historyRevision.current++;
      const conversation = {
        id: data.id,
        empty: true,

        created_at:
          data.created_at,

        updated_at:
          data.created_at,

        title:
          "Новый диалог",

        preview:
          "Задайте первый вопрос",
      };

      setConversations(
        (current) => [
          conversation,
          ...current,
        ]
      );

      setSearchMatch(null);
      setActiveConversationId(
        data.id
      );

      updateMessages(data.id, []);

      return data.id;

    } catch (error) {
      console.error(
        "Не удалось создать conversation:",
        error
      );

      return null;
    } finally {
      creatingRef.current = false;
    }
  }


  async function loadConversationMessages(conversationId) {
    if (pendingRef.current.has(conversationId)) return;
    const version = (historyVersions.current[conversationId] || 0) + 1;
    historyVersions.current[conversationId] = version;
    setLoadingByConversation((current) => ({ ...current, [conversationId]: true }));
    try {
      const data = await getMessageHistory(conversationId);
      if (historyVersions.current[conversationId] !== version) return;
      updateMessages(conversationId, mergeMessagesWithMeta(
        data, messageMetaRef.current[conversationId] || {},
      ));
    } catch (error) {
      console.error("Не удалось загрузить сообщения:", error);
    } finally {
      if (historyVersions.current[conversationId] === version) {
        setLoadingByConversation((current) => ({ ...current, [conversationId]: false }));
      }
    }
  }


  function saveMessageMeta(
    conversationId,
    messageId,
    meta
  ) {
    setMessageMetaStore(
      (current) => ({
        ...current,

        [conversationId]: {
          ...(
            current[
              conversationId
            ] || {}
          ),

          [messageId]: meta,
        },
      })
    );
  }


  function updateConversation(
    conversationId,
    userText,
    assistantText = ""
  ) {
    setConversations(
      (current) => {
        const updated =
          current.map(
            (conversation) => {
              if (
                conversation.id !==
                conversationId
              ) {
                return conversation;
              }

              const isNew =
                conversation.title ===
                "Новый диалог";

              return {
                ...conversation,
                empty: false,

                title: isNew
                  ? buildConversationTitle(
                      userText
                    )
                  : conversation.title,

                preview:
                  buildConversationPreview(
                    assistantText ||
                    userText
                  ),

                updated_at:
                  new Date()
                    .toISOString(),
              };
            }
          );

        return updated.sort(
          (a, b) =>
            new Date(
              b.updated_at
            ).getTime() -
            new Date(
              a.updated_at
            ).getTime()
        );
      }
    );
  }


  async function handleSendMessage(text) {
    const question =
      text.trim();

    if (!question || pendingRef.current.has(activeConversationId)) {
      return;
    }

    let conversationId =
      activeConversationId;

    if (!conversationId) {
      conversationId =
        await createConversation();

      if (!conversationId) {
        return;
      }
    }


    if (pendingRef.current.has(conversationId)) return;
    setSearchMatch(null);
    historyRevision.current++;
    pendingRef.current.add(conversationId);
    historyVersions.current[conversationId] = (historyVersions.current[conversationId] || 0) + 1;
    setLoadingByConversation((current) => ({ ...current, [conversationId]: false }));
    const setMessages = (update) => updateMessages(conversationId, update);

    const temporaryUserMessage = {
      id:
        `temp-user-${Date.now()}`,

      conversation_id:
        conversationId,

      role: "user",

      content: question,

      created_at:
        new Date()
          .toISOString(),
    };


    setMessages(
      (current) => [
        ...current,
        temporaryUserMessage,
      ]
    );


    updateConversation(
      conversationId,
      question
    );


    setSendingByConversation((current) => ({ ...current, [conversationId]: true }));

    const previousRequest = outgoingRequests.current[conversationId];
    const outgoing = previousRequest?.question === question
      ? previousRequest
      : { question, id: crypto.randomUUID() };
    outgoingRequests.current[conversationId] = outgoing;


    try {
      const data =
        await sendMessageRequest(
          conversationId,
          question,
          outgoing.id
        );


      const assistantText =
        data.answer ||
        data.message ||
        "Ответ не получен.";
      delete outgoingRequests.current[conversationId];


      const assistantMessage = {
        id:
          data.message_id,

        conversation_id:
          conversationId,

        role:
          "assistant",

        content:
          assistantText,

        created_at:
          new Date()
            .toISOString(),


        status:
          data.status || null,

        sources:
          data.sources || [],

        illustrations: data.illustrations ?? [],

        confidence:
          data.confidence ?? null,
      };


      setMessages(
        (current) => [
          ...current,
          assistantMessage,
        ]
      );


      saveMessageMeta(
        conversationId,
        data.message_id,
        {
          status:
            data.status || null,

          sources:
            data.sources || [],

          confidence:
            data.confidence ?? null,
        }
      );


      updateConversation(
        conversationId,
        question,
        assistantText
      );


      if (user && data.status === "not_found") refreshTickets();
    } catch (error) {
      if (error.status === 409) {
        delete outgoingRequests.current[conversationId];
        const history = await getMessageHistory(conversationId);
        setMessages(mergeMessagesWithMeta(history, messageMetaRef.current[conversationId] || {}));
        return;
      }
      console.error(
        "Ошибка отправки сообщения:",
        error
      );


      setMessages(
        (current) => [
          ...current,

          {
            id:
              `error-${Date.now()}`,

            conversation_id:
              conversationId,

            role:
              "error",

            content:
              error.userMessage ||
              "Не удалось получить ответ. Попробуйте ещё раз.",

            created_at:
              new Date()
                .toISOString(),

            status:
              "error",

            sources: [],

            failedQuestion:
              question,

            errorCode:
              error.code ||
              "UNKNOWN_ERROR",
          },
        ]
      );

    } finally {
      historyRevision.current++;
      pendingRef.current.delete(conversationId);
      setSendingByConversation((current) => ({ ...current, [conversationId]: false }));
    }
  }


  return (
    <div className="app-shell">
      {user && ticketsOpen && (
        <MyTickets
          tickets={tickets}
          error={ticketsError}
          onRetry={refreshTickets}
          unread={unread}
          onRead={markRepliesSeen}
          onClose={() => setTicketsOpen(false)}
        />
      )}
      <Sidebar
        onOpenTickets={openTickets}
        ticketCount={tickets?.length}
        user={user}

        onLogin={onLogin}
        onLogout={onLogout}
        logoutBusy={logoutBusy}
        logoutError={logoutError}
        mobile={isMobile}
        open={
          isMobile ? mobilePanel === "history" : sidebarOpen
        }

        conversations={
          conversations
        }

        activeConversationId={
          activeConversationId
        }

        onToggle={() => isMobile ? setMobilePanel(null) : setSidebarOpen((current) => !current)}

        onSelectConversation={selectConversation}

        onNewConversation={startConversation}
        onDeleteConversation={handleDeleteConversation}
        deletingId={deletingId}
        deleteError={deleteError}
        sendingByConversation={sendingByConversation}

        onOpenAbout={() => { setMobilePanel(null); setAboutOpen(true); }}
      />


      {mobilePanelOpen && (
        <button type="button" className="mobile-backdrop" aria-label="Закрыть панель" tabIndex={-1} onClick={() => setMobilePanel(null)} />
      )}

      <main className="workspace">
        <section className="chat-column" inert={mobilePanelOpen ? true : undefined}>
          <header className="mobile-toolbar">
            <button type="button" aria-label="Открыть историю диалогов" aria-controls="history-panel" aria-expanded={mobilePanel === "history"} onClick={() => setMobilePanel("history")}>☰</button>
            <strong>Умный поиск</strong>
            <button type="button" className="mobile-details-button" onClick={user ? openTickets : onLogin}>
              {user ? "Мои заявки" : "Войти"}
            </button>
          </header>

          {unread.length > 0 && !ticketsOpen && (
            <div className="reply-notice" role="status">
              Новые ответы по заявкам · {unread.length}
              <button type="button" onClick={openTickets}>Посмотреть ответ</button>
            </div>
          )}

          <ChatArea
            key={activeConversationId || "new"}
            messages={messages}
            sending={sending || (deletingId !== null && activeConversationId === deletingId)}
            loading={loadingMessages}
            onSend={handleSendMessage}
            searchMatch={searchMatch}
            onVote={handleVote}
            votes={votes}
          />
        </section>
      </main>

      {aboutOpen && (
        <div
          className="modal-backdrop"

          onClick={() =>
            setAboutOpen(false)
          }
        >
          <div
            className="about-modal"

            onClick={(event) =>
              event.stopPropagation()
            }
          >

            <div className="about-modal__top">

              <img
                src="/logo.png"
                alt="Умный поиск"
              />

              <div>
                <h2>
                  Умный поиск
                </h2>

                <p>
                  Помощь по 1С:ERP
                </p>
              </div>


              <button
                type="button"

                onClick={() =>
                  setAboutOpen(false)
                }
              >
                ×
              </button>

            </div>


            <div className="about-modal__body">

              <div className="about-card">
                <strong>
                  Поиск в знаниях
                </strong>

                <p>
                  Система ищет информацию
                  в корпоративной базе документов
                  и формирует ответ на обычный вопрос.
                </p>
              </div>


              <div className="about-card">
                <strong>
                  Проверяемый ответ
                </strong>

                <p>
                  Вместе с ответом отображаются
                  документы, на которых он основан.
                </p>
              </div>


              <div className="about-card">
                <strong>
                  Эскалация
                </strong>

                <p>
                  Если надёжного ответа нет,
                  вопрос автоматически передаётся
                  специалистам.
                </p>
              </div>

            </div>

          </div>
        </div>
      )}

    </div>
  );
}
