const KEY = "ai-search-demo-state-v1";
const now = () => new Date().toISOString();
const id = () => crypto.randomUUID();
const source = { title: "Демонстрационная инструкция", url: "/demo-guide.html" };
const message = (role, content, conversation_id) => ({ id: id(), role, content, conversation_id, created_at: now() });
const document = (title, content) => ({ id: id(), title, content, source_url: source.url, source_type: "html", is_archived: false, created_at: now(), updated_at: now() });

function seed() {
  const conversation = { id: "demo-example", title: "Пример: замена бумаги", created_at: now() };
  return {
    documents: [document("Как заменить бумагу: замена чековой ленты", "Учебная инструкция: проверьте наличие подходящей ленты и следуйте руководству производителя. Это синтетический пример для презентации."), document("Связь с кассой", "Учебный пример: проверьте питание и соединение. Не меняйте фискальные настройки без специалиста.")],
    users: [{ id: "demo-admin", email: "presenter@example.invalid", role: "admin", is_active: true }, { id: 2, email: "cashier@example.invalid", role: "kassir", is_active: true }, { id: 3, email: "specialist@example.invalid", role: "it", is_active: true }],
    conversations: [conversation],
    messages: { [conversation.id]: [message("user", "Как заменить бумагу?", conversation.id), message("assistant", "Это пример диалога из демонстрационного набора.", conversation.id)] },
    unanswered: [{ id: id(), question: "Как подключить новую модель кассы?", conversation_id: conversation.id, created_at: now() }],
    escalations: [{ id: id(), question: "Требуется специалист по подключению кассы", conversation_id: conversation.id, status: "failed", work_status: "new", assigned_to: null, resolution: "", created_at: now() }],
    sessions: {}, tickets: [], applied: {},
  };
}

export function createDemoStore(storage = globalThis.sessionStorage) {
  let state;
  try { state = JSON.parse(storage?.getItem(KEY)); } catch {}
  if (!state?.documents || !state?.sessions) state = seed();
  const save = () => { try { storage?.setItem(KEY, JSON.stringify(state)); } catch {} };
  const fail = (status, text) => { throw Object.assign(new Error(text), { status, userMessage: text, code: "DEMO_ERROR" }); };
  const find = (rows, key) => rows.find(row => String(row.id) === key) || fail(404, "Демонстрационная запись не найдена.");
  const page = (rows, query) => ({ total: rows.length, items: rows.slice(Number(query.get("offset") || 0), Number(query.get("offset") || 0) + Number(query.get("limit") || 25)) });
  function route(path, options = {}) {
    const url = new URL(path, "https://demo.invalid");
    const parts = url.pathname.split("/").filter(Boolean);
    const method = options.method || "GET";
    const data = typeof options.body === "string" ? JSON.parse(options.body) : {};
    if (path === "/health") return { status: "ok", mode: "demo" };
    if (path === "/auth/me") return state.users[0];
    if (parts[0] === "auth") return fail(403, "В демо нет регистрации и реальных сессий.");
    if (path === "/conversations" && method === "POST") {
      const row = { id: id(), title: "Новый диалог", created_at: now() };
      state.conversations.unshift(row); state.messages[row.id] = []; return row;
    }
    if (parts[0] === "conversations" && parts[2] === "messages" && method === "GET") {
      find(state.conversations, parts[1]); return state.messages[parts[1]];
    }
    if (path === "/chat/messages" && method === "POST") {
      const conversation = find(state.conversations, data.conversation_id);
      const requestKey = `chat:${conversation.id}:${data.request_id}`;
      if (data.request_id && state.applied[requestKey]) return state.applied[requestKey];
      const question = String(data.message || "").trim();
      if (!question) return fail(422, "Введите вопрос.");
      const docs = state.documents.filter(doc => !doc.is_archived);
      const words = question.toLowerCase().split(/\s+/).filter(word => word.length > 3);
      const matches = docs.filter(doc => words.some(word => `${doc.title} ${doc.content}`.toLowerCase().includes(word)));
      const escalate = /специалист|неизвестн|нет ответа/i.test(question) || !matches.length;
      const answer = escalate ? "В демонстрационной базе нет подходящего ответа. Создано учебное обращение специалисту; внешнее уведомление не отправлялось." : `Демо-ответ по локальной базе знаний (без запуска AI):\n${matches[0].content}`;
      const result = { message_id: id(), answer, status: escalate ? "escalated" : "answered", sources: escalate ? [] : matches.map(doc => ({ title: doc.title, url: source.url })), confidence: escalate ? 0 : 0.94, choices: [] };
      const assistant = { ...message("assistant", answer, conversation.id), id: result.message_id, response_meta: result };
      state.messages[conversation.id].push(message("user", question, conversation.id), assistant);
      conversation.title = question.slice(0, 40);
      if (escalate) {
        state.unanswered.unshift({ id: id(), question, conversation_id: conversation.id, created_at: now() });
        state.escalations.unshift({ id: id(), question, conversation_id: conversation.id, created_at: now(), status: "pending", work_status: "new", assigned_to: null, resolution: "" });
      }
      if (data.request_id) state.applied[requestKey] = result;
      return result;
    }
    if (parts[0] === "support") {
      if (parts[1] === "sessions") {
        if (parts.length === 2 && method === "POST") {
          const row = { id: id(), state: { _phase: "collect" }, answer: "Демо-диагностика: выберите модель кассы.", choices: ["Вики Принт", "Пирит 2Ф", "АТОЛ"].map(label => ({ id: label, label })), history: [], step: 0 };
          row.history.push(message("assistant", row.answer, row.id)); state.sessions[row.id] = row; return row;
        }
        const row = state.sessions[parts[2]] || fail(404, "Демо-диагностика не найдена.");
        if (parts.length === 3 && method === "GET") return row;
        if (parts[3] === "messages" && method === "POST") {
          const requestKey = `support:${row.id}:${data.request_id}`;
          if (data.request_id && state.applied[requestKey]) return state.applied[requestKey];
          if (["resolved", "cancelled", "ticket_created"].includes(row.state._phase)) return fail(409, "Начните новое обращение.");
          const text = String(data.message || "");
          let phase = "diagnose", answer, choices = [];
          if (/отмена/i.test(text)) { phase = "cancelled"; answer = "Учебное обращение отменено."; }
          else if (row.state._phase === "confirm") {
            phase = "ticket_created";
            const ticket = { id: id(), status: "open", version: 1, resolution: "", assigned_to: null, created_at: now(), details: { problem: row.problem || "Касса не печатает чек", environment: row.model || "Демонстрационная касса", attempts: "Проверены бумага и питание", additional_context: data.action === "send_with_details" ? text : "", sources: [source] }, history: [...row.history], events: [] };
            ticket.events.push({ id: id(), created_at: now(), payload: { status: "open" } });
            state.tickets.unshift(ticket); row.ticket_id = ticket.id;
            answer = `Учебная заявка ${ticket.id} создана. Она доступна в «Мои заявки» и в админке. Уведомления отключены.`;
          } else if (/специалист/i.test(text) || data.choice_id === "escalate") {
            phase = "confirm"; answer = "Подготовлено учебное обращение: касса не печатает. Добавьте контекст или отправьте без дополнения.";
          } else if (data.choice_id === "resolved") { phase = "resolved"; answer = "Учебная диагностика завершена. Можно начать новое обращение."; }
          else if (row.step === 0) { row.model = text; answer = "Опишите проблему. Например: касса не печатает чек."; }
          else { row.problem = text; answer = "Учебная проверка: есть ли подходящая бумага и включено ли питание? Результат проверки можно передать специалисту."; choices = [{ id: "resolved", label: "Проблема решена" }, { id: "escalate", label: "Нужен специалист" }]; }
          row.step++; row.state._phase = phase; row.answer = answer; row.choices = choices;
          row.history.push(message("user", text, row.id), message("assistant", answer, row.id));
          const result = { answer, phase, choices, ticket_id: row.ticket_id, step: row.step };
          if (data.request_id) state.applied[requestKey] = result;
          return result;
        }
      }
      if (parts[1] === "tickets") {
        if (parts.length === 2 && method === "GET") return page(state.tickets.filter(row => !url.searchParams.get("status") || row.status === url.searchParams.get("status")), url.searchParams).items;
        const row = find(state.tickets, parts[2]);
        if (method === "GET") return row;
        if (method === "PATCH") {
          if (row.version !== data.version) return fail(409, "Карточка изменилась. Обновите её.");
          if (data.status === "resolved" && !data.resolution?.trim()) return fail(422, "Укажите решение.");
          Object.assign(row, { status: data.status, resolution: data.resolution, assigned_to: data.assign_to_me ? "demo-admin" : row.assigned_to, version: row.version + 1 });
          row.events.push({ id: id(), created_at: now(), payload: { status: row.status, comment: data.comment, resolution: row.resolution } }); return row;
        }
      }
    }
    if (parts[0] === "admin") {
      const [, resource, key, action] = parts;
      if (resource === "specialists" && method === "GET") return state.users.filter(row => ["it", "admin"].includes(row.role));
      const rows = state[resource];
      if (!Array.isArray(rows) || !["documents", "users", "conversations", "unanswered", "escalations"].includes(resource)) return fail(404, "Этот раздел не поддержан в демо.");
      if (resource === "documents" && method === "POST" && (!key || key === "import")) {
        const row = key === "import" ? document("Демо: импорт по ссылке", `Учебный импорт без загрузки внешнего сайта. Указанная ссылка: ${data.url}`) : document(data.title, data.content);
        rows.unshift(row); return row;
      }
      if (!key && method === "GET") return page(rows.filter(row => resource === "documents" ? row.is_archived === (url.searchParams.get("archived") === "true") : resource === "escalations" && url.searchParams.get("work_status") ? row.work_status === url.searchParams.get("work_status") : true), url.searchParams);
      const row = find(rows, key);
      if (resource === "conversations" && action === "messages" && method === "GET") return page(state.messages[key] || [], url.searchParams);
      if (!action && method === "GET") return row;
      if (!action && method === "PATCH" && ["documents", "users", "escalations"].includes(resource)) {
        if (resource === "users" && key === "demo-admin") return fail(409, "Аккаунт ведущего нельзя изменить.");
        const fields = { documents: ["title", "content"], users: ["role", "is_active"], escalations: ["assigned_to", "work_status", "resolution"] }[resource];
        fields.forEach(field => { if (data[field] !== undefined) row[field] = data[field]; }); row.updated_at = now(); return row;
      }
      if (method === "POST" && resource === "documents" && ["archive", "restore", "reindex", "refresh"].includes(action)) {
        if (action === "archive" || action === "restore") row.is_archived = action === "archive";
        if (action === "refresh") row.content = "Демо: текст обновлён из синтетического источника без сети.";
        row.updated_at = now(); return row;
      }
      if (method === "POST" && resource === "escalations" && action === "retry-notification") { row.status = "sent"; return row; }
    }
    return fail(404, "Операция недоступна в демо. Запрос к серверу заблокирован.");
  }
  return {
    async request(path, options = {}) {
      if (options.signal?.aborted) throw options.signal.reason;
      const result = route(path, options); save();
      return structuredClone(result);
    },
    reset() { state = seed(); save(); },
  };
}

let singleton;
export async function demoRequest(path, options) {
  singleton ||= createDemoStore();
  const result = await singleton.request(path, options);
  window.dispatchEvent(new CustomEvent("demo:request", { detail: { path, method: options?.method || "GET", result } }));
  return result;
}

