import React, {useState} from "react";
import {Icon} from "./dashboard";
import {Hidden} from "./views";

function Chip({kind, children}) {
  return <span className={"chip chip-" + kind}>{children}</span>;
}

function Stat({value, total, label, color, icon}) {
  return <div className={"stat tint-" + color}>
    <span className="tile-icon"><Icon name={icon}/></span>
    <b>{value}{total != null && <small> / {total}</small>}</b><span>{label}</span>
  </div>;
}

function Button({path, token, fields, children, className}) {
  return <form action={path} method="post" encType="multipart/form-data" className="inline-form">
    <Hidden name="csrf_token" value={token}/>
    {Object.entries(fields).map(([name, value]) => <Hidden key={name} name={name} value={value}/>)}
    <button type="submit" className={className}>{children}</button>
  </form>;
}

const FILTERS = [["all", "Everyone"], ["online", "Online now"], ["in", "Logged in"], ["never", "Never logged in"]];

function Logins({people, scope}) {
  const [filter, setFilter] = useState("all");
  const shown = people.filter(p => filter === "all" || (filter === "online" ? p.online : filter === "in" ? p.firstLogin : !p.firstLogin));
  return <section className="dash-card">
    <p className="eyebrow">Showing {scope}</p>
    <div className="filter-row">{FILTERS.map(([key, label]) =>
      <button key={key} type="button" className={"pill-filter" + (filter === key ? " on" : "")} onClick={() => setFilter(key)}>{label}</button>)}</div>
    {shown.length ? <div className="scroll"><table>
      <thead><tr><th>Member</th><th>Post</th><th>Class</th><th>First login</th><th>Last seen</th><th>Status</th></tr></thead>
      <tbody>{shown.map(p => <tr key={p.id}>
        <td><span className={"mini-avatar tint-" + p.color}>{p.name.split(" ").slice(0, 2).map(w => w[0]).join("")}</span>{p.name}</td>
        <td>{p.post}</td><td>{p.cls}</td><td>{p.firstLogin || "–"}</td><td>{p.lastSeen || "–"}</td>
        <td>{p.online ? <Chip kind="done">● Online now</Chip> : p.firstLogin ? <Chip kind="info">Logged in {p.logins}×</Chip>
          : <Chip kind="alert">Never logged in</Chip>}</td>
      </tr>)}</tbody></table></div> : <p className="muted">Nobody here yet.</p>}
  </section>;
}

function Unlocks({access, token}) {
  return <>
    <section className={"dash-card switch-card tint-" + (access.on ? "grape" : "sky")}>
      <div>
        <p className="eyebrow">Initial tasks first</p>
        <h2>{access.on ? "On: members see only their initial task" : "Off: everyone sees the full dashboard"}</h2>
        <p className="muted">{access.on
          ? `${access.locked} members are on their initial task. Unlock each one once their task is checked.`
          : "Turn this on to show members only their initial task until you unlock them."}
          {" "}Secretaries, General Secretaries and the President always see everything.</p>
      </div>
      <Button path="/access/mode" token={token} fields={{mode: access.on ? "off" : "on"}} className={access.on ? "secondary" : ""}>
        {access.on ? "Turn off for everyone" : "Turn on"}</Button>
    </section>
    {access.on && <section className="dash-card">
      <div className="section-head">
        <div><p className="eyebrow">Unlock dashboards</p><h2>{access.ready} ready to unlock</h2>
          <p className="muted">Ready means their initial task is checked: test passed, review or case study accepted, or chapter approved.</p></div>
        {access.ready > 0 && <Button path="/access/unlock" token={token} fields={{action: "verified"}} className="btn-big">
          Unlock all {access.ready} checked</Button>}
      </div>
      <div className="scroll"><table>
        <thead><tr><th>Member</th><th>Post</th><th>Class</th><th>Initial task</th><th>Due</th><th>Dashboard</th><th></th></tr></thead>
        <tbody>{access.rows.map(r => <tr key={r.id + r.post}>
          <td>{r.name}</td><td>{r.post}</td><td>{r.cls}</td>
          <td><Chip kind={r.taskKind}>{r.task}</Chip></td><td>{r.due || "–"}</td>
          <td>{r.unlocked ? <Chip kind="done">Unlocked {r.unlockedAt}</Chip> : <Chip kind="todo">🔒 Initial task only</Chip>}</td>
          <td>{r.unlocked
            ? <Button path="/access/unlock" token={token} fields={{action: "lock", person_id: r.id}} className="secondary">Lock again</Button>
            : <Button path="/access/unlock" token={token} fields={{action: "unlock", person_id: r.id}}
                className={r.verified ? "" : "secondary"}>Unlock</Button>}</td>
        </tr>)}</tbody></table></div>
    </section>}
  </>;
}

const DONE = {unlock: "Dashboard unlocked.", lock: "Member is back to their initial task only.", mode: "Setting saved."};

export function AccessPage({scope, stats, people, access, token, tab, done}) {
  const [open, setOpen] = useState(tab === "access" && access ? "access" : "logins");
  const message = done && (DONE[done] || (done.startsWith("bulk") ? `Unlocked ${done.slice(4)} dashboards.` : ""));
  return <div className="access-page">
    {message && <p role="status">{message}</p>}
    <div className="stats">
      <Stat value={stats.online} label="Online now" color="leaf" icon="wifi"/>
      <Stat value={stats.loggedIn} total={stats.members} label="Have logged in" color="sky" icon="check"/>
      <Stat value={stats.members - stats.loggedIn} label="Never logged in" color="coral" icon="clock"/>
      {access && <Stat value={access.ready} label="Ready to unlock" color="grape" icon="lock"/>}
    </div>
    {access && <div className="actions">
      <button type="button" aria-expanded={open === "logins"} onClick={() => setOpen("logins")}>Who's logged in</button>
      <button type="button" aria-expanded={open === "access"} onClick={() => setOpen("access")}>Unlock dashboards</button>
    </div>}
    {open === "access" && access ? <Unlocks access={access} token={token}/> : <Logins people={people} scope={scope}/>}
  </div>;
}
