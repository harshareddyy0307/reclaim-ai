import { useState } from "react";
import { Link } from "react-router-dom";
import { Bell, MailOpen } from "lucide-react";
import { type Notification, type Page } from "../api/models";
import { useAction, useResource } from "../api/hooks";
import { post } from "../api/client";
import {
  PageTitle,
  Resource,
  Empty,
  Pager,
  Status,
  dateText,
  Problem,
  pretty,
} from "../components/ui";
export default function Notifications() {
  const [page, setPage] = useState(1),
    [filter, setFilter] = useState("");
  const state = useResource<Page<Notification>>(
    "/notifications?" +
      new URLSearchParams({ read: filter, page: String(page) }),
  );
  const action = useAction();
  return (
    <>
      <PageTitle
        title="Notifications"
        subtitle="Match alerts, verification decisions and recovery updates."
      />
      <label className="compact-field">
        Read status
        <select
          value={filter}
          onChange={(e) => {
            setPage(1);
            setFilter(e.target.value);
          }}
        >
          <option value="">All notifications</option>
          <option value="false">Unread</option>
          <option value="true">Read</option>
        </select>
      </label>
      <Resource state={state}>
        {(d) =>
          d.items.length ? (
            <>
              <div className="stack">
                {d.items.map((n) => (
                  <article className="panel" key={n.id}>
                    <div className="tag-row">
                      <Bell size={16} />
                      <Status>{n.read ? "Read" : "Unread"}</Status>
                      <small>
                        {pretty(n.kind)} · {dateText(n.at)}
                      </small>
                    </div>
                    <h2>{n.title}</h2>
                    <p>{n.body}</p>
                    <div className="action-row">
                      <Link
                        to={"/app/reports/" + encodeURIComponent(n.reportId)}
                        className="btn small"
                      >
                        Related report
                      </Link>
                      <button
                        className="btn small"
                        disabled={action.pending}
                        onClick={() =>
                          action.run(
                            (s) =>
                              post(
                                "/notifications/" +
                                  encodeURIComponent(n.id) +
                                  "/read",
                                { read: !n.read },
                                s,
                              ),
                            () => {
                              state.reload();
                              window.dispatchEvent(
                                new Event("reclaim-notifications-change"),
                              );
                            },
                          )
                        }
                      >
                        <MailOpen size={15} />
                        {n.read ? "Mark unread" : "Mark read"}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
              <Pager
                page={page}
                total={d.total}
                size={d.pageSize}
                onChange={setPage}
              />
            </>
          ) : (
            <Empty title="No notifications to show" />
          )
        }
      </Resource>
      {action.error && <Problem error={new Error(action.error)} />}
    </>
  );
}
