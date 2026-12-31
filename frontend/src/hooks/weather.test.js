import test from 'node:test'
import assert from 'node:assert/strict'
import { weatherLook, weatherText } from './weather.js'

test('draws what falls, blows or hangs in the air', () => {
  assert.ok(weatherLook({ condition: 'pouring' }).rain > weatherLook({ condition: 'rainy' }).rain)
  assert.ok(weatherLook({ condition: 'snowy' }).isSnowy && weatherLook({ condition: 'snowy' }).rain === 0)
  assert.ok(weatherLook({ condition: 'fog' }).isFoggy && weatherLook({ condition: 'windy-variant' }).isWindy)
  const storm = weatherLook({ condition: 'lightning-rainy' })
  assert.ok(storm.isStormy && storm.rain)
})

test('a home without weather has a clear sky', () => {
  const { clouds, rain, isGrey } = weatherLook(null)
  assert.deepEqual([clouds, rain, isGrey], [0, 0, false])
})

test('names conditions, also ones it does not know', () => {
  assert.equal(weatherText('partlycloudy'), 'Partly cloudy')
  assert.equal(weatherText('dust-storm'), 'dust storm')
})

test('rain and snow stay on the ground', () => {
  assert.deepEqual(['sunny', 'pouring', 'snowy-rainy', 'cloudy'].map(condition => weatherLook({ condition }).ground), ['dry', 'wet', 'snow', 'dry'])
})
