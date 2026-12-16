import { useEffect, useState } from "react";
import { adminRequest, downloadAnalytics } from "../../api/client";
import { dateLabel, errorLabel } from "./AdminPanel";

const PERIODS = [
  { days: 1, label: "24 часа" },
  { days: 7, label: "7 дней" },
  { days: 30, label: "30 дней" },
];

function TimelineChart({ data }) {
  if (!data?.length) return <div className="ad-chart-empty">Нет данных за выбранный период</div>;
  const w = 680, h = 210, padL = 34, padR = 16, padT = 18, padB = 30;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;
  const maxVal = Math.max(1, ...data.map((d) => Math.max(d.answered, d.problems)));
  const stepX = data.length > 1 ? innerW / (data.length - 1) : innerW / 2;

  const toCoords = (key) =>
    data.map((d, i) => {
      const x = padL + (data.length > 1 ? i * stepX : innerW / 2);
      const y = padT + innerH - (d[key] / maxVal) * innerH;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });

  const ansPts = toCoords("answered");
  const probPts = toCoords("problems");

  return (
    <div className="ad-svg-wrap">
      <svg viewBox={`0 0 ${w} ${h}`} className="ad-svg-chart" role="img" aria-label="Динамика ответов и проблем">
        {[0, 0.5, 1].map((t) => {
          const y = padT + innerH * (1 - t);
          return (
            <g key={t}>
              <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="#e3ece6" strokeDasharray="3 3" />
              <text x={padL - 6} y={y + 4} textAnchor="end" fontSize="10" fill="#7a9083">{Math.round(maxVal * t)}</text>
            </g>
          );
        })}
        {data.length > 1 && (
          <>
            <polyline fill="none" stroke="#0d8064" strokeWidth="2.5" strokeLinejoin="round" points={ansPts.join(" ")} />
            <polyline fill="none" stroke="#d9534f" strokeWidth="2.5" strokeLinejoin="round" points={probPts.join(" ")} />
          </>
        )}
        {data.map((d, i) => {
          const x = padL + (data.length > 1 ? i * stepX : innerW / 2);
          const yA = padT + innerH - (d.answered / maxVal) * innerH;
          const yP = padT + innerH - (d.problems / maxVal) * innerH;
          const showLabel = data.length <= 12 || i % Math.ceil(data.length / 8) === 0 || i === data.length - 1;
          return (
            <g key={i}>
              <circle cx={x} cy={yA} r="3.5" fill="#0d8064"><title>{`${d.label}: Успешно — ${d.answered}`}</title></circle>
              <circle cx={x} cy={yP} r="3.5" fill="#d9534f"><title>{`${d.label}: Проблемы — ${d.problems}`}</title></circle>
              {showLabel && (
                <text x={x} y={h - 8} textAnchor="middle" fontSize="10" fill="#6f8679">{d.label}</text>
              )}
            </g>
          );
        })}
      </svg>
      <div className="ad-chart-legend">
        <span><i style={{ background: "#0d8064" }} /> Успешные ответы</span>
        <span><i style={{ background: "#d9534f" }} /> Не найдено / ошибки</span>
      </div>
    </div>
  );
}

function HourlyChart({ data }) {
  const maxVal = Math.max(1, ...(data || []).map((d) => d.total));
  return (
    <div className="ad-hourly-bars">
      {(data || []).map((item) => {
        const totalPct = Math.round((item.total / maxVal) * 100);
        const probPct = item.total > 0 ? Math.round((item.problems / item.total) * 100) : 0;
        return (
          <div key={item.hour} className="ad-hour-col" title={`${item.hour} — Всего: ${item.total}, проблем: ${item.problems}`}>
            <div className="ad-hour-track">
              <div className="ad-hour-fill" style={{ height: `${totalPct}%` }}>
                {item.problems > 0 && <div className="ad-hour-prob" style={{ height: `${probPct}%` }} />}
              </div>
            </div>
            <span>{item.hour.slice(0, 2)}</span>
          </div>
        );
      })}
    </div>
  );
}

function AnswerFeedback({ days }) {
  const limit = 5;
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setPage(null);
    adminRequest(`analytics/feedback?days=${days}&limit=${limit}&offset=${offset}`, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        if (offset && offset >= data.total) setOffset(0);
        else setPage(data);
      })
      .catch((e) => { if (!controller.signal.aborted) setError(errorLabel(e)); });
    return () => controller.abort();
  }, [days, offset, retry]);

  return (
    <article className="ad-card ad-chart-box ad-feedback">
      <div className="ad-chart-head">
        <h3>Оценки ответов</h3>
        <span>Учитывается последняя оценка каждого ответа за выбранный период</span>
      </div>
      {error ? (
        <div role="alert">{error} <button className="ad-button" onClick={() => setRetry((n) => n + 1)}>Повторить</button></div>
      ) : !page ? <div role="status">Загружаем оценки…</div> : (
        <>
          <div className="ad-vote-counts">
            <strong>👍 Полезно · {page.positive}</strong>
            <strong>👎 Не помогло · {page.total}</strong>
          </div>
          {page.total > 0
            ? <p>Ответы с отрицательной оценкой. Раскройте вопрос, чтобы прочитать ответ.</p>
            : <p>Отрицательных оценок за этот период нет.</p>}
          {page.items.map((item) => (
            <details key={item.id}>
              <summary>
                {item.question}
                <time dateTime={item.rated_at}>{dateLabel(item.rated_at)}</time>
              </summary>
              <p>{item.answer}</p>
            </details>
          ))}
          {page.total > limit && (
            <footer className="ad-pagination ad-no-print">
              <span>{offset + 1}–{offset + page.items.length} из {page.total}</span>
              <div>
                <button className="ad-button" disabled={!offset} aria-label="Предыдущие оценки"
                  onClick={() => setOffset(offset - limit)}>←</button>
                <button className="ad-button" disabled={offset + limit >= page.total} aria-label="Следующие оценки"
                  onClick={() => setOffset(offset + limit)}>→</button>
              </div>
            </footer>
          )}
        </>
      )}
    </article>
  );
}

export default function AdminDashboard({ onNavigate }) {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [rev, setRev] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");

  async function exportReport() {
    setExporting(true);
    setExportError("");
    try {
      await downloadAnalytics(days);
    } catch (e) {
      setExportError(errorLabel(e));
    } finally {
      setExporting(false);
    }
  }

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    adminRequest(`analytics/dashboard?days=${days}`, { signal: controller.signal })
      .then((res) => { if (active) setData(res); })
      .catch((e) => { if (active) setError(errorLabel(e)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [days, rev]);

  const ov = data?.overview || {};
  const maxEq = Math.max(1, ...(data?.equipment_breakdown || []).map((e) => e.count));
  const totalTickets = Math.max(1, ov.total_tickets || 1);

  return (
    <section className="ad-content ad-dashboard">
      <div className="ad-heading">
        <div>
          <span className="ad-eyebrow">АНАЛИТИКА И КОНТРОЛЬ КАЧЕСТВА</span>
          <h1>Дашборд системы</h1>
          <p>Вопросы и оценки за выбранный период. Заявки, специалисты и открытые темы показаны на текущий момент.</p>
        </div>
        <div className="ad-heading-actions ad-no-print">
          <div className="ad-period-switch" role="group" aria-label="Период">
            {PERIODS.map((p) => (
              <button
                key={p.days}
                type="button"
                className={`ad-button${days === p.days ? " ad-primary" : ""}`}
                disabled={exporting}
                aria-pressed={days === p.days}
                onClick={() => { setDays(p.days); setExportError(""); }}
              >
                {p.label}
              </button>
            ))}
          </div>
          <button type="button" className="ad-button" onClick={() => setRev((v) => v + 1)}>↻ Обновить</button>
          <button type="button" className="ad-button ad-primary" disabled={loading || exporting || !!error} onClick={exportReport}>
            {exporting ? "Готовим отчёт…" : "Скачать Excel"}
          </button>
          <button type="button" className="ad-button" onClick={() => window.print()}>🖨 Печать / PDF</button>
        </div>
      </div>

      {exportError && <div role="alert" className="ad-error">Не удалось скачать отчёт. {exportError}</div>}
      {loading ? (
        <div className="ad-empty" role="status"><span className="ad-spinner" />Собираем аналитику…</div>
      ) : error ? (
        <div className="ad-error" role="alert">{error} <button className="ad-button" onClick={() => setRev((v) => v + 1)}>Повторить</button></div>
      ) : data && (
        <>
          {data.spike_alert && (
            <div className="ad-spike-banner" role="alert">
              <div>
                <strong>⚠ Всплеск проблем в {data.spike_alert.time}</strong>
                <p>Зафиксировано <strong>{data.spike_alert.problems_count}</strong> неотвеченных запросов подряд. Частая причина: <em>«{data.spike_alert.top_question}»</em>.</p>
              </div>
              <button type="button" className="ad-button ad-no-print" onClick={() => onNavigate("unanswered")}>Перейти к пробелам →</button>
            </div>
          )}

          {/* 4 главные KPI карточки */}
          <div className="ad-kpi-grid">
            <div className="ad-kpi-card">
              <span>Успешных ответов RAG</span>
              <strong>{ov.answer_rate ?? 0}%</strong>
              <small>{ov.answered_count ?? 0} из {ov.total_questions ?? 0} вопросов</small>
            </div>
            <div className="ad-kpi-card">
              <span>Всего запросов</span>
              <strong>{ov.total_questions ?? 0}</strong>
              <small>За последние {days === 1 ? "24 часа" : `${days} дн.`}</small>
            </div>
            <div className="ad-kpi-card ad-kpi-card--warn" onClick={() => onNavigate("unanswered")} style={{ cursor: "pointer" }}>
              <span>Открытых пробелов (тем)</span>
              <strong>{ov.open_clusters_count ?? 0}</strong>
              <small>Ждут добавления в базу знаний</small>
            </div>
            <div className="ad-kpi-card" onClick={() => onNavigate("escalations")} style={{ cursor: "pointer" }}>
              <span>Активных заявок в IT</span>
              <strong>{ov.open_tickets ?? 0}</strong>
              <small>Всего заявок: {ov.total_tickets ?? 0} · Документов в БЗ: {ov.active_documents_count ?? 0}</small>
            </div>
          </div>

          <AnswerFeedback key={`${days}-${rev}`} days={days} />

          {/* Ряд 1: Таймлайн + Почасовая активность */}
          <div className="ad-charts-grid">
            <article className="ad-card ad-chart-box">
              <div className="ad-chart-head">
                <h3>Динамика вопросов и всплески проблем</h3>
                <span>Успешные ответы против пробелов по времени</span>
              </div>
              <TimelineChart data={data.timeline} />
            </article>

            <article className="ad-card ad-chart-box">
              <div className="ad-chart-head">
                <h3>Нагрузка по часам суток (00:00 – 23:00)</h3>
                <span>Зелёный — всего запросов, красный — доля проблем</span>
              </div>
              <HourlyChart data={data.hourly_distribution} />
            </article>
          </div>

          {/* Ряд 2: Оборудование + Статусы заявок + Специалисты */}
          <div className="ad-charts-grid ad-charts-grid--three">
            <article className="ad-card ad-chart-box">
              <div className="ad-chart-head">
                <h3>Распределение по кассам</h3>
                <span>Какие модели вызывают больше вопросов</span>
              </div>
              <div className="ad-hbar-list">
                {(data.equipment_breakdown || []).map((eq) => (
                  <div key={eq.name} className="ad-hbar-row">
                    <div className="ad-hbar-meta"><span>{eq.name}</span><strong>{eq.count}</strong></div>
                    <div className="ad-hbar-track"><div className="ad-hbar-fill" style={{ width: `${Math.round((eq.count / maxEq) * 100)}%` }} /></div>
                  </div>
                ))}
              </div>
            </article>

            <article className="ad-card ad-chart-box">
              <div className="ad-chart-head">
                <h3>Воронка заявок в поддержку</h3>
                <span>Соотношение новых, в работе и закрытых</span>
              </div>
              <div className="ad-hbar-list">
                {(data.tickets_by_status || []).map((st) => {
                  const color = st.status === "Новые" ? "#e09f3e" : st.status === "В работе" ? "#3b82f6" : "#0d8064";
                  const pct = Math.round((st.count / totalTickets) * 100);
                  return (
                    <div key={st.status} className="ad-hbar-row">
                      <div className="ad-hbar-meta">
                        <span>{st.status}</span>
                        <strong>{st.count} ({pct}%)</strong>
                      </div>
                      <div className="ad-hbar-track">
                        <div className="ad-hbar-fill" style={{ width: `${pct}%`, background: color }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </article>

            <article className="ad-card ad-chart-box">
              <div className="ad-chart-head">
                <h3>Эффективность IT-специалистов</h3>
                <span>Закрытые заявки / всего назначено</span>
              </div>
              {!(data.specialists_load || []).length ? (
                <div className="ad-chart-empty">Специалисты ещё не брали заявки</div>
              ) : (
                <div className="ad-hbar-list">
                  {data.specialists_load.map((sp) => {
                    const pct = sp.total > 0 ? Math.round((sp.resolved / sp.total) * 100) : 0;
                    return (
                      <div key={sp.email} className="ad-hbar-row">
                        <div className="ad-hbar-meta">
                          <span>{sp.email}</span>
                          <strong>{sp.resolved} / {sp.total}</strong>
                        </div>
                        <div className="ad-hbar-track">
                          <div className="ad-hbar-fill" style={{ width: `${pct}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </article>
          </div>

          {/* Ряд 3: Топ-5 пробелов в базе знаний */}
          <article className="ad-card ad-chart-box" style={{ marginTop: 20 }}>
            <div className="ad-chart-head" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <h3>Топ-5 нерешённых тем (приоритет для базы знаний)</h3>
                <span>Сгруппировано нейросетью Qwen3 Embeddings</span>
              </div>
              <button type="button" className="ad-button ad-no-print" onClick={() => onNavigate("unanswered")}>
                Все пробелы ({ov.open_clusters_count ?? 0}) →
              </button>
            </div>
            {!(data.top_gaps || []).length ? (
              <div className="ad-chart-empty">Все вопросы пользователей закрыты!</div>
            ) : (
              <div className="ad-gaps-list">
                {data.top_gaps.map((gap, idx) => (
                  <div key={gap.cluster_key || idx} className="ad-gap-row">
                    <span className="ad-gap-rank">#{idx + 1}</span>
                    <strong>{gap.question}</strong>
                    <span className="ad-badge ad-badge--not_found">{gap.unique_users_count} чел. ({gap.total_attempts} раз)</span>
                  </div>
                ))}
              </div>
            )}
          </article>
        </>
      )}
    </section>
  );
}
