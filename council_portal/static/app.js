/* Progressive enhancement for Eurotools Council Portal */
(function () {
  "use strict";

  // 1. Live word count + autosave for Academic Analyst Induction
  var inductionForm = document.getElementById("induction-form");
  if (inductionForm) {
    var draftEndpoint = inductionForm.getAttribute("data-autosave-url");
    var csrfInput = inductionForm.querySelector('input[name="csrf_token"]');
    var statusEl = document.getElementById("autosave-status");
    var maxWords = parseInt(inductionForm.getAttribute("data-max-words") || "100", 10);
    var textareas = inductionForm.querySelectorAll("textarea[data-question-id]");
    var timer = null;

    function countWords(text) {
      var trimmed = (text || "").trim();
      if (!trimmed) return 0;
      return trimmed.split(/\s+/).length;
    }

    function updateCounter(ta) {
      var qid = ta.getAttribute("data-question-id");
      var counter = document.getElementById("wc-" + qid);
      if (!counter) return;
      var wc = countWords(ta.value);
      counter.textContent = wc + " / " + maxWords + " words";
      if (wc > maxWords) {
        counter.classList.add("over");
      } else {
        counter.classList.remove("over");
      }
    }

    function saveDraft() {
      if (!draftEndpoint || !csrfInput) return;
      if (statusEl) statusEl.textContent = "Saving...";
      var payload = { csrf_token: csrfInput.value, answers: {} };
      textareas.forEach(function (ta) {
        payload.answers[ta.getAttribute("data-question-id")] = ta.value;
      });
      fetch(draftEndpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      })
        .then(function (resp) {
          if (!resp.ok) throw new Error("Save failed");
          return resp.json();
        })
        .then(function () {
          if (statusEl) statusEl.textContent = "Saved";
        })
        .catch(function () {
          if (statusEl) {
            statusEl.innerHTML = 'Not saved — <button type="button" class="btn btn-sm" id="retry-save-btn">Retry</button>';
            var retryBtn = document.getElementById("retry-save-btn");
            if (retryBtn) retryBtn.addEventListener("click", saveDraft);
          }
        });
    }

    textareas.forEach(function (ta) {
      updateCounter(ta);
      ta.addEventListener("input", function () {
        updateCounter(ta);
        if (statusEl) statusEl.textContent = "Saving...";
        clearTimeout(timer);
        timer = setTimeout(saveDraft, 600);
      });
    });

    // Preserve reader's scroll position when moving between visits and answers
    var scrollKey = "induction_scroll_" + (inductionForm.getAttribute("data-assignment-id") || "");
    var savedY = sessionStorage.getItem(scrollKey);
    if (savedY) {
      window.scrollTo(0, parseInt(savedY, 10) || 0);
    }
    window.addEventListener("scroll", function () {
      sessionStorage.setItem(scrollKey, String(window.scrollY));
    });
  }

  // 2. Dynamic session row builder for Student Support Series Builder
  var addRowBtn = document.getElementById("add-meeting-row-btn");
  var rowsContainer = document.getElementById("meeting-rows-container");
  if (addRowBtn && rowsContainer) {
    addRowBtn.addEventListener("click", function () {
      var maxRows = parseInt(rowsContainer.getAttribute("data-max-rows") || "10", 10);
      var count = rowsContainer.querySelectorAll(".meeting-row").length;
      if (count >= maxRows) return;
      var firstRow = rowsContainer.querySelector(".meeting-row");
      if (!firstRow) return;
      var clone = firstRow.cloneNode(true);
      clone.querySelectorAll("input").forEach(function (inp) {
        if (inp.type === "date") inp.value = "";
      });
      var heading = clone.querySelector(".meeting-row-title");
      if (heading) heading.textContent = "Session " + (count + 1);
      rowsContainer.appendChild(clone);
    });
  }
})();
