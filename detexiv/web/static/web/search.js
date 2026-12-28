// The search page works without this script. With it, htmx replaces the results when
// somebody chooses a filter or turns the page, and the rest of the page stays.

// Leave out filters that are not used, so that addresses stay short.
addEventListener("formdata", ({ formData }) => {
  for (const [name, value] of [...formData]) {
    if (!value) formData.delete(name);
  }
});

// If somebody has changed the text in the search box, choosing a filter is like pressing
// the button.
const searchBox = document.querySelector("[name=q]");
addEventListener("htmx:configRequest", (event) => {
  const { elt } = event.detail;
  if (elt === searchBox.form && searchBox.value !== searchBox.defaultValue) {
    event.preventDefault();
    elt.requestSubmit();
  }
});

// An answer without results is an error, and one from another address is a translation.
// Let the browser load these as normal pages.
addEventListener("htmx:beforeSwap", (event) => {
  const { pathInfo, xhr } = event.detail;
  const address = new URL(pathInfo.finalRequestPath, location.href).href;
  if (!xhr.responseText.includes('id="results"') || xhr.responseURL !== address) {
    event.preventDefault();
    location.assign(xhr.responseURL);
  }
});
addEventListener("htmx:sendError", ({ detail }) => {
  location.assign(detail.pathInfo.finalRequestPath);
});

// The link that turned the page is gone, so continue at the top like on a new page.
addEventListener("htmx:afterSettle", ({ detail }) => {
  if (detail.boosted) document.getElementById("summary").focus();
});
