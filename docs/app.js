const owner = "puff-dayo";
const repo = "wxReader";

async function loadLatestRelease() {
  const versionEl = document.getElementById("release-version");
  const dateEl = document.getElementById("release-date");
  const downloadsEl = document.getElementById("release-downloads");
  const linksEl = document.getElementById("download-links");
  const notesEl = document.getElementById("release-notes-link");
  if (!versionEl || !dateEl || !downloadsEl || !linksEl) return;

  try {
    const response = await fetch(
      `https://api.github.com/repos/${owner}/${repo}/releases/latest`
    );
    if (!response.ok) throw new Error(`GitHub API error: ${response.status}`);
    const release = await response.json();
    const assets = release.assets || [];
    versionEl.textContent = release.name || release.tag_name;
    dateEl.textContent = new Date(release.published_at).toLocaleDateString(undefined, {
      year: "numeric", month: "long", day: "numeric"
    });
    downloadsEl.textContent = assets.reduce(
      (total, asset) => total + (asset.download_count || 0), 0
    ).toLocaleString();
    if (notesEl) notesEl.href = release.html_url;
    const links = assets.map(asset => {
      const link = document.createElement("a");
      link.className = "button";
      link.href = asset.browser_download_url;
      link.textContent = `Download ${asset.name}`;
      return link;
    });
    if (links.length) linksEl.replaceChildren(...links);
  } catch (error) {
    versionEl.textContent = "See GitHub";
    dateEl.textContent = "See GitHub";
    downloadsEl.textContent = "Unavailable";
    console.error(error);
  }
}

loadLatestRelease();
