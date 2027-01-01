/* Hide the contributor carousel when profiles cannot load. */
(function () {
  const status = document.getElementById("communityContributorsStatus");
  if (status) {
    const tidy = () => {
      if (!/could not load/i.test(status.textContent)) return;
      document.querySelectorAll(".community-marquee, .community-marquee-toolbar").forEach((el) => { el.hidden = true; });
    };
    new MutationObserver(tidy).observe(status, { childList: true, subtree: true, characterData: true });
    tidy();
  }
})();
