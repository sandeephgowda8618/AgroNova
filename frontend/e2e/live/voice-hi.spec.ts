import { test } from '@playwright/test'
import { voiceJourney, voiceLaunch } from './voice'

test.use(voiceLaunch('hi'))
voiceJourney('hi', /टमाटर/)
