import React from "react";
<<<<<<< HEAD
import {Field, DataTable, Panels} from "./views";
import {createRoot} from "react-dom/client";
import {Assignment} from "./assignment.jsx";
import {Calendar, Members, Post, Upload} from "./screens";
import {Chapter} from "./chapter";
=======
import {createRoot} from "react-dom/client";
import {Assignment} from "./assignment";
import {ChapterTask} from "./chapter";
import {Calendar, DataTable, DropFile, Field, Panels, PortalForm} from "./views";
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577

function Logo() {
  return <img className="school-logo" src="/static/school-logo.png" alt="Euro International School"/>;
}

function Header({user, links, title}) {
  return <header><Logo/><nav>{links.map(([path, name]) =>
    <a key={path} href={path} className={name === title ? "current" : ""}>{name}</a>
  )}</nav><aside>{user.admin && <span className="badge">Admin Console</span>}
    <strong>{user.name}</strong>{user.role}
    <PortalForm path="/logout" token={user.csrf} submit="Sign Out"/>
  </aside></header>;
}

<<<<<<< HEAD
function PageBody({body, token}) {
  const render = nodes => <PageBody body={nodes} token={token}/>;
  return body.map((m,i) => {
    switch(m.view) {
      case "field": return <Field key={i} {...m}/>;
      case "table": return <DataTable key={i} {...m}/>;
      case "panels": return <Panels key={i} {...m} render={render}/>;
      case "form": {
        const role=m.fields.find(f=>["mentor","analyst","curator"].includes(f.name))?.name;
        return <Post key={i} {...m}>{role ? <Assignment fields={m.fields} role={role}/> : render(m.fields)}</Post>;
      }
      case "chapter": return <Chapter key={i} {...m} token={token}/>;
      case "calendar": return <Calendar key={i} {...m} token={token}/>;
      case "members": return <Members key={i} {...m} token={token}/>;
      case "auth": return <section key={i} className="card"><h1>{m.title}</h1>{m.message && <p>{m.message}</p>}
        {render(m.fields)}{m.recovery && <a href="/forgot-password">Forgot Password?</a>}</section>;
      case "heading": return <h1 key={i}>{m.text}</h1>;
      case "subheading": return <h2 key={i}>{m.text}</h2>;
      case "notice": return <p key={i}>{m.text}</p>;
      case "link": return <a key={i} href={m.href} download={m.download}>{m.text}</a>;
      case "hidden": return <input key={i} type="hidden" name={m.name} value={m.value}/>;
      case "questions": return <React.Fragment key={i}>{m.items.map((q,j)=><label key={j}>{q}<textarea required name={"answer"+j}/></label>)}</React.Fragment>;
      case "tasks": return <section key={i}>{m.items.length ? m.items.map(r=><p key={r.chapter_task_id}><a href={"/council/curriculum/tasks/"+r.chapter_task_id}>{r.subject} · {r.chapter_title}</a> · {r.deadline} · {r.status}</p>) : <p>No tasks assigned.</p>}</section>;
      case "importHelp": return <p key={i}>Import a file with the columns Grade, Subject, Chapter Title and Subtopic.</p>;
      case "upload": return <Upload key={i}/>;
      case "error": return <section key={i}><h1>{m.title}</h1><p>{m.message}</p><button onClick={()=>history.back()}>Go back</button> <a href="/">Home</a></section>;
      default: throw Error("Unknown portal view: "+m.view);
    }
  });
=======
function render(model) {
  if (Array.isArray(model)) return model.map((child, index) =>
    <React.Fragment key={index}>{render(child)}</React.Fragment>);
  if (model == null || typeof model !== "object") return model;
  const {view, props} = model;
  switch (view) {
    case "element": {
      const {tag, props: attributes, children} = props;
      return children.length
        ? React.createElement(tag, attributes, render(children))
        : React.createElement(tag, attributes);
    }
    case "field": return <Field {...props}/>;
    case "table": return <DataTable {...props}/>;
    case "panels": return <Panels {...props} render={render}/>;
    case "form": return <PortalForm {...props}>{render(props.fields)}</PortalForm>;
    case "assignment": return <Assignment {...props}/>;
    case "dropFile": return <DropFile/>;
    case "calendar": return <Calendar {...props}/>;
    case "error": return <section className="card banner-danger">
      <h1>{props.title}</h1>{props.message && <p role="alert">{props.message}</p>}
      {props.back ? <button type="button" onClick={() => window.history.back()}>Go back and edit</button>
        : <a href={props.home ? "/" : "/activity"}>{props.home ? "Home" : "My Activity"}</a>}
    </section>;
    case "chapter": return <ChapterTask {...props}/>;
    default: throw new Error("Unknown portal view: " + view);
  }
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
}

function Portal({page}) {
  return <>{page.user && <Header {...page}/>}<main className={page.user ? "" : "public"}>
    {page.messages.map((message, i) => <p role="status" key={i}>{message}</p>)}
<<<<<<< HEAD
    {!page.user && <Logo/>}<PageBody body={page.body} token={page.csrf}/></main></>;
=======
    {!page.user && <Logo/>}{render(page.body)}</main></>;
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
}

createRoot(document.getElementById("portal")).render(<Portal page={JSON.parse(document.getElementById("page-data").textContent)}/>);
