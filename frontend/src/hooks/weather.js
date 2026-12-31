// Home Assistant's weather conditions: what to call them, and how they look over the house.

const WEATHER = {
  'clear-night': 'Clear', sunny: 'Sunny', partlycloudy: 'Partly cloudy', cloudy: 'Cloudy', fog: 'Fog', rainy: 'Rain', pouring: 'Heavy rain',
  snowy: 'Snow', 'snowy-rainy': 'Sleet', hail: 'Hail', lightning: 'Thunder', 'lightning-rainy': 'Thunderstorm',
  windy: 'Windy', 'windy-variant': 'Windy', exceptional: 'Extreme weather',
}
export const weatherText = (condition) => WEATHER[condition] ?? condition.replaceAll('-', ' ')

/** What a condition of Home Assistant means for the drawing. */
export function weatherLook(weather) {
  const condition = weather?.condition ?? ''
  const isSnowy = condition.startsWith('snowy')
  const rain = { rainy: 1, 'lightning-rainy': 2, pouring: 2, 'snowy-rainy': 1, hail: 1 }[condition] ?? 0
  return {
    isSnowy, rain,
    ground: isSnowy ? 'snow' : rain ? 'wet' : 'dry',
    isFoggy: condition === 'fog',
    isWindy: condition.startsWith('windy'),
    isStormy: condition.startsWith('lightning'),
    isGrey: isSnowy || rain > 0 || ['cloudy', 'fog', 'lightning', 'exceptional'].includes(condition),
    clouds: ['', 'sunny', 'clear-night'].includes(condition) ? 0 : ['partlycloudy', 'windy'].includes(condition) ? 2 : 4,
  }
}
