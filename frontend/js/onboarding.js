/* ── ONBOARDING TOUR ───────────────────────────── */

(function () {
  const STORAGE_KEY = 'qyx_onboarding_completed';

  const steps = [
    {
      title: 'Welcome to Qyverix AI!',
      description: 'Let’s take a quick tour of the features that will help you understand, debug, and improve your code.',
      target: null
    },
    {
      title: 'Your Code Editor',
      description: 'Paste your code here or upload a file to get started with AI-powered analysis.',
      target: '#codeEditor'
    },
    {
      title: 'Choose Your Language',
      description: 'Select the programming language of your code for more accurate analysis.',
      target: '#langSelect'
    },
    {
      title: 'Choose an Analysis Mode',
      description: 'Select the analysis mode you need to explain, debug, or improve your code.',
      target: '.mode-row'
    },
    {
      title: 'Analyze Your Code',
      description: 'Click Analyze to let Qyverix AI examine your code and generate useful insights.',
      target: '#analyzeBtn'
    },
    {
      title: 'Explore Your Results',
      description: 'View code explanations, detected bugs, and improvement suggestions in the results section.',
      target: '.result-tabs'
    }
  ];

  let currentStep = 0;
  let overlay = null;
  let dialog = null;

  function clearHighlight() {
    document.querySelectorAll('.onboarding-highlight')
      .forEach(element => {
        element.classList.remove('onboarding-highlight');
      });
  }

  function closeTour(completed = false) {
    document.removeEventListener('keydown', handleKeyboard);
    clearHighlight();

    if (overlay) {
      overlay.remove();
      overlay = null;
      dialog = null;
    }

    if (completed) {
      localStorage.setItem(STORAGE_KEY, 'true');
    }
  }

  function showStep(index) {
    clearHighlight();

    currentStep = index;

    const step = steps[currentStep];

    if (step.target) {
      const target = document.querySelector(step.target);

      if (target) {
        target.classList.add('onboarding-highlight');

        target.scrollIntoView({
          behavior: 'smooth',
          block: 'center'
        });
      }
    }

    dialog.innerHTML = `
      <div class="onboarding-progress">
        Step ${currentStep + 1} of ${steps.length}
      </div>

      <h2 id="onboardingTitle">${step.title}</h2>

      <p>${step.description}</p>

      <div class="onboarding-actions">
        <button type="button" class="onboarding-skip">
          Skip tour
        </button>

        <div>
          ${currentStep > 0 ? `
            <button type="button" class="onboarding-prev">
              Previous
            </button>
          ` : ''}

          <button type="button" class="onboarding-next">
            ${currentStep === steps.length - 1 ? 'Finish' : 'Next'}
          </button>
        </div>
      </div>
    `;

    dialog.querySelector('.onboarding-skip')
      .addEventListener('click', () => closeTour(true));

    dialog.querySelector('.onboarding-next')
      .addEventListener('click', () => {
        if (currentStep === steps.length - 1) {
          closeTour(true);
        } else {
          showStep(currentStep + 1);
        }
      });

    const previousButton = dialog.querySelector('.onboarding-prev');

    if (previousButton) {
      previousButton.addEventListener('click', () => {
        showStep(currentStep - 1);
      });
    }

    dialog.querySelector('.onboarding-next').focus();
  }

  function startTour() {
    if (localStorage.getItem(STORAGE_KEY) === 'true') {
      return;
    }

    overlay = document.createElement('div');
    overlay.className = 'onboarding-overlay';

    dialog = document.createElement('div');
    dialog.className = 'onboarding-dialog';

    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'onboardingTitle');

    overlay.appendChild(dialog);
    document.body.appendChild(overlay);

    document.addEventListener('keydown', handleKeyboard);

    showStep(0);
  }

  function handleKeyboard(event) {
    if (event.key === 'Escape' && overlay) {
      closeTour();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startTour, { once: true });
  } else {
    startTour();
  }
})();