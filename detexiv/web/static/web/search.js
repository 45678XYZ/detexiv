// The search page works without this script. With it, htmx replaces the results when
// somebody chooses a filter or turns the page, and the rest of the page stays.

// Leave out filters that are not used, so that addresses stay short.
addEventListener("formdata", ({ formData }) => {
  for (const [name, value] of [...formData]) {
    if (!value) formData.delete(name);
  }
});

// An answer without results is an error, or a paper whose arXiv ID is in the search box.
// Let the browser load these as normal pages.
addEventListener("htmx:beforeSwap", (event) => {
  if (!event.detail.xhr.responseText.includes('id="results"')) {
    event.preventDefault();
    location.assign(event.detail.xhr.responseURL);
  }
});
addEventListener("htmx:sendError", ({ detail }) => {
  location.assign(detail.pathInfo.finalRequestPath);
});

// The link that turned the page is gone, so continue at the top like on a new page.
addEventListener("htmx:afterSettle", ({ detail }) => {
  if (detail.boosted) document.getElementById("summary").focus();
});
