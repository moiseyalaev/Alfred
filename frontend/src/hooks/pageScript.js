/** Whether the server has another page than the open one. `address` is where this page's script came from. */
export function isOutdated(address, current) {
  const own = address?.match(/\/assets\/([^/?#]+\.js)/)?.[1]
  return Boolean(own && current && own !== current) // no hashed name in development
}
