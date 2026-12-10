document.addEventListener("click", event => {
  const toggle = event.target.closest("[data-panel]");
  if (toggle) {
    const open = toggle.getAttribute("aria-expanded") !== "true";
    for (const button of toggle.parentElement.querySelectorAll("[data-panel]")) {
      const active = open && toggle === button;
      button.setAttribute("aria-expanded", String(active));
      document.getElementById(button.dataset.panel).hidden = !active;
    }
  }
  event.target.closest("[data-dialog]")?.nextElementSibling.showModal();
});

function options(select, pairs) {
  select.replaceChildren(...[...pairs].map(([id, label]) => new Option(label, id)));
}

for (const form of document.forms) {
  const role = ["mentor","analyst","curator"].find(key => form.elements.namedItem(key));
  if (!role) continue;
  const inputs = form.elements;
  let catalog = [], generation = 0;
  function concepts() {
    const target = form.querySelector("[data-concepts]");
    target.replaceChildren();
    form.querySelector("[data-all]").checked = false;
    for (const item of catalog.filter(row => row.chapter_id === inputs.chapter.value && row.concept_id)) {
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox"; box.name = "concept_ids"; box.value = item.concept_id;
      label.append(box, document.createTextNode(item.concept_title)); target.append(label);
    }
  }
  function chapters() {
    options(inputs.chapter, new Map(catalog.filter(row => row.subject === inputs.subject.value).map(row => [row.chapter_id,row.chapter_title])));
    concepts();
  }
  async function refresh() {
    const current = ++generation;
    const query = new URLSearchParams({grade:inputs.grade.value, date:inputs.date?.value || ""});
    options(inputs[role], []);
    try {
      const response = await fetch("/candidates/"+role+"?"+query);
      if (!response.ok) throw new Error();
      const people = await response.json();
      if (current !== generation) return;
      options(inputs[role], people.map(p => [p.person_id,p.full_name+" — "+p.grade+"th "+p.section+
        (role==="mentor" ? " ("+p.workload+" sessions that week)" : role==="curator" ? " ("+p.workload+" pending tasks)" : "")]));
      if (role==="curator") {
        const response = await fetch("/council/curriculum/options?"+query);
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (current !== generation) return;
        catalog = data;
        options(inputs.subject, [...new Set(data.map(row=>row.subject))].map(s=>[s,s]));
        chapters();
      }
    } catch {
      if (current === generation) options(inputs[role], [["","Could not load members. Select the grade again."]]);
    }
  }
  if (role==="curator") {
    inputs.subject.addEventListener("change",chapters);
    inputs.chapter.addEventListener("change",concepts);
    form.querySelector("[data-all]").addEventListener("change",e => {
      for (const box of form.querySelectorAll("[name=concept_ids]")) box.checked=e.target.checked;
    });
  }
  if (role==="analyst") {
    const venue = () => { inputs.venue.value = inputs.grade.value+"th "+inputs.section.value; };
    inputs.section.addEventListener("change",venue); inputs.grade.addEventListener("change",venue); venue();
  }
  inputs.request_id?.addEventListener("change", () => {
    const details = inputs.request_id.selectedOptions[0]?.dataset.request;
    if (details) {
      for (const [key,value] of Object.entries(JSON.parse(details))) inputs[key].value=value;
      refresh();
    }
  });
  inputs.grade.addEventListener("change",refresh); inputs.date?.addEventListener("change",refresh); refresh();
}

for (const target of document.querySelectorAll(".drop")) {
  target.addEventListener("dragover",e=>{e.preventDefault();target.classList.add("over");});
  target.addEventListener("dragleave",()=>target.classList.remove("over"));
  target.addEventListener("drop",e=>{
    e.preventDefault();target.classList.remove("over");
    target.querySelector("input").files=e.dataTransfer.files;
  });
}
