import { expect, test } from '@playwright/test'
import { signInMockAgent } from './helpers'

test.beforeEach(async ({ page }) => {
  await signInMockAgent(page)
})

test('agent sees retail hotline calls with masked callers and the call timeline', async ({ page }) => {
  await page.getByRole('link', { name: 'Phone calls' }).click()
  await expect(page.getByRole('heading', { name: 'Retail hotline calls' })).toBeVisible()
  const row = page.getByRole('row', { name: /\*{7}0039/ })
  await expect(row).toContainText('Completed by AI')
  await expect(row).toContainText('Balance, Transactions, Goodbye')
  await expect(row).toContainText('LKR 11.80')
  await row.click()
  await expect(page.getByText('Call opened')).toBeVisible()
  await expect(page.getByText('Transcripts and typed digits are not stored')).toBeVisible()
  await page.getByRole('link', { name: 'Review queue' }).click()
  await expect(page.getByText('Pick a case from the queue')).toBeVisible()
})
