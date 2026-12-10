import React from "react";
import {createRoot} from "react-dom/client";
import {Assignment} from "./assignment";
import {ChapterTask} from "./chapter";
import {Calendar, DataTable, DropFile, Field, Panels, PasswordForm, PortalForm} from "./views";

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
    case "passwordForm": return <PasswordForm {...props}/>;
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
}

function Portal({page}) {
  return <>{page.user && <Header {...page}/>}<main className={page.user ? "" : "public"}>
    {page.messages.map((message, i) => <p role="status" key={i}>{message}</p>)}
    {!page.user && <Logo/>}{render(page.body)}</main></>;
}

createRoot(document.getElementById("portal")).render(<Portal page={JSON.parse(document.getElementById("page-data").textContent)}/>);
