import axios from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, tokenStore } from './api.js'

const original = api.defaults.adapter

beforeEach(() => {
  tokenStore.setSession({ access_token: 'old', refresh_token: 'r1' })
  api.defaults.adapter = async (config) => {
    if (config.headers.Authorization === 'Bearer new') return { data: 'ok', status: 200, headers: {}, config }
    return Promise.reject({ config, response: { status: 401 } })
  }
})

afterEach(() => {
  api.defaults.adapter = original
  tokenStore.clear()
  vi.restoreAllMocks()
})

describe('token refresh', () => {
  it.each([undefined, { status: 429 }, { status: 503 }])('keeps the session on a temporary failure %o', async (response) => {
    vi.spyOn(axios, 'post').mockRejectedValue({ response })
    await expect(api.get('/auth/me')).rejects.toBeTruthy()
    expect(tokenStore.getRefresh()).toBe('r1')
  })

  it('signs out when the refresh token is rejected', async () => {
    vi.spyOn(axios, 'post').mockRejectedValue({ response: { status: 401 } })
    await expect(api.get('/auth/me')).rejects.toBeTruthy()
    expect(tokenStore.getRefresh()).toBe('')
  })

  it('uses the session another tab already refreshed', async () => {
    vi.spyOn(axios, 'post').mockImplementation(async () => {
      tokenStore.setSession({ access_token: 'new', refresh_token: 'r2' })
      throw { response: { status: 401 } }
    })
    await expect(api.get('/auth/me')).resolves.toMatchObject({ data: 'ok' })
  })
})
