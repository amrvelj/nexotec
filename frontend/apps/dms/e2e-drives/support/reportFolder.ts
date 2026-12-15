// KAN-1177 (review 1, F9): a reporter's folder is resolved against the config file's folder, as
// Playwright resolves the HTML reporter's, never against the directory the run was started from:
// started elsewhere, the files would land where git does not ignore them and the secret scan would
// read a folder that does not exist.

import { dirname, resolve } from 'node:path'
import type { FullConfig } from '@playwright/test/reporter'

/** `folder` as the config names it, resolved against the config file's folder. */
export function reportFolder(config: Pick<FullConfig, 'configFile'>, folder: string): string {
  return resolve(config.configFile ? dirname(config.configFile) : process.cwd(), folder)
}
