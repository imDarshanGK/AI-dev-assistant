(() => {
  const palette = document.getElementById('commandPalette');
  const opener = document.getElementById('commandPaletteOpen');
  const search = document.getElementById('commandSearch');
  const list = document.getElementById('commandList');
  const emptyState = document.getElementById('commandEmpty');

  if (!palette || !opener || !search || !list || !emptyState) return;

  const commands = [
    {
      label: 'Focus code editor',
      detail: 'Jump to the editor and start typing',
      keywords: 'editor code input focus',
      run: () => {
        const editor = document.getElementById('codeEditor');
        editor?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        editor?.focus();
      },
    },
    {
      label: 'Analyze code',
      detail: 'Run the selected analysis mode',
      keywords: 'run analyze review scan',
      run: () => document.getElementById('analyzeBtn')?.click(),
    },
    {
      label: 'Load sample code',
      detail: 'Try the sample for the selected language',
      keywords: 'example demo sample',
      run: () => window.loadSample?.(),
    },
    {
      label: 'Clear editor',
      detail: 'Remove the current code and results',
      keywords: 'reset delete empty',
      run: () => document.getElementById('clearBtn')?.click(),
    },
    {
      label: 'Upload source file',
      detail: 'Choose a source file or project archive',
      keywords: 'open browse file zip import',
      run: () => document.getElementById('fileInput')?.click(),
    },
    {
      label: 'Toggle color theme',
      detail: 'Switch between dark and light themes',
      keywords: 'appearance dark light mode',
      run: () => document.getElementById('themeToggle')?.click(),
    },
    {
      label: 'Open account dashboard',
      detail: 'Sign in or view your saved account data',
      keywords: 'account login signup user profile',
      run: () => document.getElementById('accountOpen')?.click(),
    },
    {
      label: 'Open live collaboration',
      detail: 'Join or create a shared editing session',
      keywords: 'collaboration websocket live users',
      run: () => document.getElementById('collabToggleBtn')?.click(),
    },
    {
      label: 'View community contributors',
      detail: 'Scroll to the GitHub contributor wall',
      keywords: 'community github contributors open source',
      run: () => document.getElementById('community')?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
    },
    {
      label: 'Check API diagnostics',
      detail: 'Ping the backend and database readiness',
      keywords: 'api ping health database diagnostics',
      run: () => document.getElementById('pingBtn')?.click(),
    },
    {
      label: 'Go to analysis history',
      detail: 'Search, filter, and revisit past analyses',
      keywords: 'history past search results',
      run: () => {
        const panel = document.getElementById('queryHistoryPanel');
        panel?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        document.getElementById('historySearchInput')?.focus({ preventScroll: true });
      },
    },
    {
      label: 'View analysis results',
      detail: 'Jump to the latest report',
      keywords: 'results report explain debug suggestions',
      run: () => {
        const pane = document.getElementById('pane-explain');
        pane?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        pane?.focus({ preventScroll: true });
      },
    },
  ];

  let returnFocusTarget = null;
  let restoreFocusOnClose = true;

  function renderCommands() {
    const query = search.value.trim().toLocaleLowerCase();
    const matches = commands.filter((command) =>
      `${command.label} ${command.detail} ${command.keywords}`
        .toLocaleLowerCase()
        .includes(query),
    );

    list.replaceChildren();
    matches.forEach((command) => {
      const item = document.createElement('li');
      const button = document.createElement('button');
      const label = document.createElement('span');
      const detail = document.createElement('small');

      button.type = 'button';
      button.className = 'command-item';
      label.textContent = command.label;
      detail.textContent = command.detail;
      button.append(label, detail);
      button.addEventListener('click', () => {
        restoreFocusOnClose = false;
        palette.close();
        command.run();
      });
      item.append(button);
      list.append(item);
    });

    emptyState.hidden = matches.length > 0;
  }

  function openPalette() {
    if (palette.open) {
      search.focus();
      return;
    }

    returnFocusTarget = document.activeElement;
    restoreFocusOnClose = true;
    search.value = '';
    renderCommands();
    palette.showModal();
    search.focus();
  }

  opener.addEventListener('click', openPalette);
  search.addEventListener('input', renderCommands);

  palette.addEventListener('click', (event) => {
    if (event.target === palette) palette.close();
  });

  palette.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      palette.close();
      return;
    }

    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;

    const buttons = [...list.querySelectorAll('.command-item')];
    if (!buttons.length) return;

    event.preventDefault();
    const currentIndex = buttons.indexOf(document.activeElement);
    const step = event.key === 'ArrowDown' ? 1 : -1;
    const nextIndex = currentIndex < 0
      ? (step > 0 ? 0 : buttons.length - 1)
      : (currentIndex + step + buttons.length) % buttons.length;
    buttons[nextIndex].focus();
  });

  palette.addEventListener('close', () => {
    if (restoreFocusOnClose && returnFocusTarget?.isConnected) {
      returnFocusTarget.focus();
    }
    returnFocusTarget = null;
    restoreFocusOnClose = true;
  });

  document.addEventListener('keydown', (event) => {
    if (
      (event.ctrlKey || event.metaKey) &&
      !event.altKey &&
      !event.shiftKey &&
      event.key.toLowerCase() === 'k'
    ) {
      event.preventDefault();
      openPalette();
    }
  });
})();
