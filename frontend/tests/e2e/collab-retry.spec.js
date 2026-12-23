import { test, expect } from '@playwright/test';

const INITIAL_ROOM_CODE = 'print("initial")';
const PRESERVED_LOCAL_CODE = 'print("local unsaved edit")';
const RETRY_ROOM_VERSION = 2;

// Intercept collaboration WebSockets so tests can simulate drops and inspect retries.
async function setupMockCollabSocket(page) {
  const state = { connections: 0, updates: [], activeSocket: null };

  await page.routeWebSocket(/\/collaboration\/ws\//, (ws) => {
    state.connections += 1;
    const connIndex = state.connections;
    state.activeSocket = ws;

    const initialPayload = {
      type: 'session_state',
      sessionId: 'retry-room',
      clientId: `client-${connIndex}`,
      code: connIndex === 1 ? INITIAL_ROOM_CODE : 'print("stale server code")',
      language: 'python',
      version: connIndex === 1 ? 1 : RETRY_ROOM_VERSION,
      comments: [],
      users: [{ id: `client-${connIndex}`, name: 'Dhiraj', color: '#5b9cf6' }],
    };
    ws.send(JSON.stringify(initialPayload));

    ws.onMessage((raw) => {
      try {
        const msg = JSON.parse(String(raw));
        if (msg.type === 'code_update') {
          state.updates.push(msg);
          ws.send(
            JSON.stringify({
              type: 'code_update',
              code: msg.code,
              language: msg.language,
              version: (msg.version || 0) + 1,
              senderId: `client-${connIndex}`,
            }),
          );
        }
      } catch {
        // Ignore malformed frames in mock handler.
      }
    });
  });

  return state;
}

// Verify unexpected socket drop shows Retry Sync and preserves local edits on reconnect.
test('retries failed collaboration sync without losing local editor edits', async ({ page }) => {
  const wsState = await setupMockCollabSocket(page);
  await page.goto('/app/');

  await page.locator('#collabToggleBtn').click();
  await page.locator('#collabSession').fill('retry-room');
  await page.locator('#collabJoinBtn').click();

  await expect(page.locator('#codeEditor')).toHaveValue(INITIAL_ROOM_CODE);
  await expect(page.locator('#collabRetryBtn')).toBeHidden();

  // Simulate sudden connection loss, then add local edits while offline.
  await wsState.activeSocket.close();
  await expect(page.locator('#collabRetryBtn')).toBeVisible();
  await page.locator('#codeEditor').fill(PRESERVED_LOCAL_CODE);

  // Clicking Retry Sync reconnects, keeps local edits, and uploads them cleanly.
  await page.locator('#collabRetryBtn').click();
  await expect(page.locator('#collabRetryBtn')).toBeHidden();
  await expect(page.locator('#codeEditor')).toHaveValue(PRESERVED_LOCAL_CODE);
  // The editor already contains the local edit before the mock receives it.
  await expect.poll(() => wsState.updates.at(-1)).toMatchObject({
    code: PRESERVED_LOCAL_CODE,
    version: RETRY_ROOM_VERSION,
  });
  expect(wsState.connections).toBe(2);
});

// Verify manual Leave keeps Retry Sync hidden.
test('hides retry button after intentional disconnect', async ({ page }) => {
  await setupMockCollabSocket(page);
  await page.goto('/app/');

  await page.locator('#collabToggleBtn').click();
  await page.locator('#collabSession').fill('retry-room');
  await page.locator('#collabJoinBtn').click();
  await expect(page.locator('#collabLeaveBtn')).toBeEnabled();

  await page.locator('#collabLeaveBtn').click();
  await expect(page.locator('#collabRetryBtn')).toBeHidden();
});
