import { test } from '@playwright/test'
import { voiceJourney, voiceLaunch } from './voice'

test.use(voiceLaunch('en'))
voiceJourney('en', /potato/i)
