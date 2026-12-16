import {
  useEffect,
  useRef,
  useState,
} from "react";

import { rateAnswer } from "../api/client";
import { Icon } from "./Icons.jsx";
import { ReplyText } from "./ReplyText";


function AssistantIcon() {
  return (
    <div
      className="assistant-avatar"
      aria-hidden="true"
    >
      ✦
    </div>
  );
}


function getSourceUrl(source) {
  const url = source?.url?.trim();

  if (!url) {
    return null;
  }

  if (
    url.startsWith("http://") ||
    url.startsWith("https://") ||
    url.startsWith("/")
  ) {
    return url;
  }

  return null;
}


function MessageSourceItem({
  source,
  index,
}) {
  const url = getSourceUrl(source);

  const content = (
    <>
      <span className="message-source__icon">
        ▤
      </span>

      <span className="message-source__title">
        {source.title || "Источник"}
      </span>

      {url && (
        <Icon
          name="external"
          size={13}
          className="message-source__external"
        />
      )}
    </>
  );

  if (!url) {
    return (
      <div
        key={`source-${source.title}-${index}`}
        className="message-source message-source--static"
        title="Ссылка на источник недоступна"
      >
        {content}
      </div>
    );
  }

  return (
    <a
      key={`${url}-${index}`}
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="message-source message-source--clickable"
      title="Открыть источник"
    >
      {content}
    </a>
  );
}


function MessageSources({ sources }) {
  if (!sources?.length) {
    return null;
  }

  return (
    <div className="message-sources">
      <div className="message-sources__label">
        Источники
      </div>

      <div className="message-sources__items">
        {sources.map((source, index) => (
          <MessageSourceItem
            key={`${source.url || source.title}-${index}`}
            source={source}
            index={index}
          />
        ))}
      </div>
    </div>
  );
}


async function copyToClipboard(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }

  const textarea = document.createElement("textarea");

  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";

  document.body.appendChild(textarea);

  textarea.select();
  document.execCommand("copy");

  document.body.removeChild(textarea);
}


export default function ChatArea({
  messages,
  sending,
  loading,
  onSend,
  feedbackEnabled = false,
}) {
  const [value, setValue] = useState("");
  const [copiedMessageId, setCopiedMessageId] = useState(null);
  const [feedback, setFeedback] = useState({});
  const [feedbackBusy, setFeedbackBusy] = useState({});
  const [feedbackErrors, setFeedbackErrors] = useState({});
  const feedbackPending = useRef(new Set());
  function currentRating(message) {
    return Object.hasOwn(feedback, message.id) ? feedback[message.id] : message.response_meta?.feedback?.rating ?? null;
  }
  async function submitFeedback(message, rating) {
    if (feedbackPending.current.has(message.id)) return;
    feedbackPending.current.add(message.id);
    setFeedbackBusy((prev) => ({ ...prev, [message.id]: true }));
    setFeedbackErrors((prev) => ({ ...prev, [message.id]: "" }));
    try {
      const result = await rateAnswer(message.conversation_id, message.id, currentRating(message) === rating ? null : rating);
      setFeedback((prev) => ({ ...prev, [message.id]: result.rating }));
    } catch {
      setFeedbackErrors((prev) => ({ ...prev, [message.id]: "Оценка не сохранена. Повторите попытку." }));
    } finally {
      feedbackPending.current.delete(message.id);
      setFeedbackBusy((prev) => ({ ...prev, [message.id]: false }));
    }
  }

  const messagesRef = useRef(null);
  const copiedTimerRef = useRef(null);


  useEffect(() => {
    if (!messagesRef.current) {
      return;
    }

    messagesRef.current.scrollTo({
      top: messagesRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages, sending]);


  useEffect(() => {
    return () => {
      if (copiedTimerRef.current) {
        clearTimeout(copiedTimerRef.current);
      }
    };
  }, []);


  function submit(event) {
    event.preventDefault();

    const text = value.trim();

    if (!text || sending) {
      return;
    }

    onSend(text);
    setValue("");
  }


  function handleKeyDown(event) {
    if (
      event.key === "Enter" &&
      !event.shiftKey
    ) {
      event.preventDefault();
      submit(event);
    }
  }


  async function handleCopy(message) {
    if (!message?.content) {
      return;
    }

    try {
      await copyToClipboard(message.content);

      setCopiedMessageId(message.id);

      if (copiedTimerRef.current) {
        clearTimeout(copiedTimerRef.current);
      }

      copiedTimerRef.current = setTimeout(() => {
        setCopiedMessageId(null);
      }, 1400);

    } catch (error) {
      console.error(
        "Не удалось скопировать ответ:",
        error
      );
    }
  }


  function findPreviousUserQuestion(messageIndex) {
    for (
      let index = messageIndex - 1;
      index >= 0;
      index -= 1
    ) {
      if (messages[index]?.role === "user") {
        return messages[index];
      }
    }

    return null;
  }


  function handleRetry(messageIndex) {
    if (sending) {
      return;
    }

    const currentMessage =
      messages[messageIndex];

    const retryText =
      currentMessage?.failedQuestion ||
      findPreviousUserQuestion(messageIndex)?.content;

    if (!retryText) {
      return;
    }

    onSend(retryText);
  }


  return (
    <div className="chat-area">
      <aside className="knowledge-banner" aria-label="База знаний">
        <strong>База знаний 1С:ERP</strong>
        <a href="https://its.1c.ru/db/erp25ltsdoc" target="_blank" rel="noopener noreferrer">Руководство 2.5 LTS ↗</a>
      </aside>

      <div
        className="chat-messages"
        ref={messagesRef}
      >
        <div className="chat-thread">

          {loading ? (
            <div className="chat-empty">
              Загружаем диалог…
            </div>
          ) : messages.length === 0 ? (
            <div className="chat-empty">

              <div className="chat-empty__mark">
                ✦
              </div>

              <strong>
                Что хотите узнать?
              </strong>

              <span>
                Например, как посмотреть другие цены на товар в форме подбора?
              </span>
            </div>
          ) : (
            messages.map((message, messageIndex) => {
              const user =
                message.role === "user";

              const error =
                message.role === "error" ||
                message.status === "error";

              const copied =
                copiedMessageId === message.id;

              return (
                <div
                  key={message.id}
                  id={`message-${message.id}`}

                  className={[
                    "message-row",

                    user
                      ? "message-row--user"
                      : "message-row--assistant",

                    message.status === "escalated"
                      ? "message-row--escalated"
                      : "",

                    error
                      ? "message-row--error"
                      : "",
                  ].join(" ")}
                >

                  {user ? (
                    <div className="message-bubble message-bubble--user">
                      <div className="message-text">
                        {message.content}
                      </div>
                    </div>
                  ) : (
                    <>
                      <AssistantIcon />

                      <div className="assistant-response">

                        <div className="assistant-response__body">

                          {message.status === "escalated" && (
                            <div className="assistant-response__status">
                              Передано специалистам
                            </div>
                          )}

                          {error && (
                            <div className="assistant-response__status assistant-response__status--error">
                              Не удалось получить ответ
                            </div>
                          )}

                          <div className="message-text">
                            <ReplyText
                              text={message.content}
                              messageId={message.id}
                              illustrations={message.illustrations}
                            />
                          </div>

                        </div>

                        {!error && (
                          <MessageSources
                            sources={message.sources}
                          />
                        )}

                        <div className="assistant-response__actions">
                          {!error && feedbackEnabled && message.role === "assistant" && /^[0-9a-f-]{36}$/i.test(message.id || "") && /^[0-9a-f-]{36}$/i.test(message.conversation_id || "") && <>
                            {["up", "down"].map((rating) => <button key={rating} type="button"
                              className={`message-action${currentRating(message) === rating ? " is-success" : ""}`}
                              aria-label={rating === "up" ? "Полезный ответ" : "Неполезный ответ"}
                              aria-pressed={currentRating(message) === rating}
                              disabled={Boolean(feedbackBusy[message.id])} onClick={() => submitFeedback(message, rating)}>
                              {rating === "up" ? "👍" : "👎"}
                            </button>)}
                            {feedbackErrors[message.id] && <small role="alert">{feedbackErrors[message.id]}</small>}
                          </>}
                          {!error && (
                            <button
                              type="button"
                              className={[
                                "message-action",
                                copied
                                  ? "is-success"
                                  : "",
                              ].join(" ")}
                              onClick={() =>
                                handleCopy(message)
                              }
                              title={
                                copied
                                  ? "Скопировано"
                                  : "Копировать ответ"
                              }
                              aria-label={
                                copied
                                  ? "Ответ скопирован"
                                  : "Копировать ответ"
                              }
                            >
                              <Icon
                                name={
                                  copied
                                    ? "check"
                                    : "copy"
                                }
                                size={15}
                              />

                              {copied && (
                                <span>
                                  Скопировано
                                </span>
                              )}
                            </button>
                          )}

                          <button
                            type="button"
                            className={[
                              "message-action",
                              error
                                ? "message-action--retry-error"
                                : "",
                            ].join(" ")}
                            onClick={() =>
                              handleRetry(messageIndex)
                            }
                            disabled={sending}
                            title="Повторить запрос"
                            aria-label="Повторить запрос"
                          >
                            <Icon
                              name="refresh"
                              size={15}
                            />

                            {error && (
                              <span>
                                Повторить
                              </span>
                            )}
                          </button>
                        </div>

                      </div>
                    </>
                  )}

                </div>
              );
            })
          )}


          {sending && (
            <div className="message-row message-row--assistant">

              <AssistantIcon />

              <div className="assistant-response">

                <div className="assistant-response__body">

                  <div className="typing-dots">
                    <span />
                    <span />
                    <span />
                  </div>

                </div>

              </div>

            </div>
          )}

        </div>
      </div>


      <div className="composer-shell">

        <form
          className="composer"
          onSubmit={submit}
        >

          <textarea
            rows={1}
            value={value}

            onChange={(event) =>
              setValue(event.target.value)
            }

            onKeyDown={handleKeyDown}

            placeholder="Задайте вопрос о 1С:ERP…"

            className="composer-input"
          />


          <button
            type="submit"

            className="composer-send"

            disabled={
              sending ||
              !value.trim()
            }
          >
            ➤
          </button>

        </form>

      </div>

    </div>
  );
}
