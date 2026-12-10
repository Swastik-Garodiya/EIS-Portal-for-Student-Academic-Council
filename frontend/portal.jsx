import React, {useEffect, useRef} from "react";
import {Field, DataTable, Panels} from "./views";
import {createRoot} from "react-dom/client";
import parse, {attributesToProps, domToReact} from "html-react-parser";
import {initializeAssignment} from "./assignment";

function Logo() {
  return <img className="school-logo" src="/static/school-logo.png" alt="Euro International School"/>;
}

function Header({user, links, title}) {
  return <header><Logo/><nav>{links.map(([path, name]) =>
    <a key={path} href={path} className={name === title ? "current" : ""}>{name}</a>
  )}</nav><aside>{user.admin && <span className="badge">Admin Console</span>}
    <strong>{user.name}</strong>{user.role}
    <form method="post" action="/logout"><input type="hidden" name="csrf_token" value={user.csrf}/>
      <button>Sign Out</button></form></aside></header>;
}

function PortalForm({children, ...props}) {
  const ref = useRef(null);
  useEffect(() => { initializeAssignment(ref.current); }, []);
  return <form {...props} ref={ref}>{children}</form>;
}

function PageBody({body}) {
  const render = fragment => parse(fragment, options);
  const options = {replace(node) {
    const a = node.attribs;
    if (!a) return;
    const props = attributesToProps(a, node.name);
    const children = () => domToReact(node.children, options);
    if (node.name === "form") return <PortalForm {...props}>{children()}</PortalForm>;
    if (node.name === "portal-view") {
      const model = JSON.parse(a["data-props"]);
      switch (a["data-view"]) {
        case "field": return <Field {...model}/>;
        case "table": return <DataTable {...model}/>;
        case "panels": return <Panels {...model} render={render}/>;
        case "form": return <PortalForm method="post" action={model.path} encType="multipart/form-data">
          {model.token && <input type="hidden" name="csrf_token" value={model.token}/>}
          {render(model.fields)}<button>{model.submit}</button>
        </PortalForm>;
      }
    }
    if ("data-dialog" in a)
      return <button {...props} onClick={e => e.currentTarget.nextElementSibling.showModal()}>{children()}</button>;
    if (node.name === "label" && a.class === "drop")
      return <label {...props} onDragOver={e => {e.preventDefault(); e.currentTarget.classList.add("over");}}
        onDragLeave={e => e.currentTarget.classList.remove("over")} onDrop={e => {
          e.preventDefault(); e.currentTarget.classList.remove("over");
          e.currentTarget.querySelector("input").files = e.dataTransfer.files;
        }}>{children()}</label>;
  }};
  return parse(body, options);
}

function Portal({page}) {
  return <>{page.user && <Header {...page}/>}<main className={page.user ? "" : "public"}>
    {page.messages.map((message, i) => <p role="status" key={i}>{message}</p>)}
    {!page.user && <Logo/>}<PageBody body={page.body}/></main></>;
}

createRoot(document.getElementById("portal")).render(<Portal page={JSON.parse(document.getElementById("page-data").textContent)}/>);
