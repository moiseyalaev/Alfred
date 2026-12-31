# A map of your real home

The home screen draws a house from the names of your rooms. If you give Alfred a map, admins can switch it to a picture of the real thing, with **House** and **Map** at the top right. Without a map nothing changes.

The map is more than a picture. Alfred reads it when it matters where something is: which sensor hangs next to which door, how many walls are between a plug that drops out and its hub, which windows get the afternoon sun. It also shows two things without Claude, at no cost:

- devices that stopped responding, and whether they are all in one place
- devices that stand in one room on the map but in another in Home Assistant. Under **Edit**, a button moves such a device to the right room

## Make one

Give Claude a picture that already has the walls right, and ask for a map in the format below:

- **The map of a robot vacuum** is the best start. It is measured, and every phone app of a vacuum shows it. Say which side faces north, and one distance you measured yourself, because the scale is a guess otherwise.
- A floor plan from when you bought or rented the home, or from a scanning app, works as well.
- A video or photos help with doors, windows, furniture and where the devices are. They are poor at sizes, so don't start from them alone.

Then open **Map** on the home screen, paste the text and press **Use this map**. Nothing in it can switch a device.

## Look around

Tap a room to look inside, and a device in it to see its state or switch it. Lamps that are on light up their room.

- **Turn and tilt:** drag with one finger or the mouse. The walls between you and the rooms get lower, so that they never hide anything.
- **Zoom and move:** pinch or scroll to zoom, and drag with two fingers or the right mouse button to move.
- **Buttons:** turn left or right, look from above as on a floor plan, and **Reset view** to get back to the start.

Around the home you see the weather and time of day from Home Assistant: rain, snow, fog, clouds, sun or stars. The garden is only decoration. Its trees, flowers and paths don't come from your map, and a tree that would hide a room goes away as you turn.

The map needs a browser with WebGL, which every current one has. It loads only when you open it and draws only when something changes.

## Change it

Press **Edit** on the map.

- **Devices:** search for one, then drag it to its spot or tap where it is. "Blink it" makes a lamp blink, to find out which one it is. Drag a device to move it.
- **Rooms:** tap a room, then drag its walls or type the size you measured, such as `12' 6"` or `3.8 m`. The rooms next to it adjust.

Every change is saved at once, and the arrow undoes it. Doors, windows, furniture and new rooms can't be drawn there yet: copy the map with **Another map, or a copy of this one**, have it changed, and paste it again.

## Who sees it

Only admins. Members don't get the switch, the server refuses them the map, and Alfred doesn't use it in their chats. It is kept in the same database as your chats and never leaves your home, with one exception: when Alfred looks at it to answer you, the room names, sizes and spots go to Claude as text. The pictures you made it from aren't stored in the app.

## The format

JSON, in meters. `x` grows to the right and `y` down, from any starting point.

```json
{
  "north": 0,
  "floors": ["Ground"],
  "rooms": [
    { "name": "Living room", "x": 0, "y": 0, "w": 5, "h": 4, "surface": "carpet" },
    { "name": "Kitchen", "x": 5, "y": 0, "w": 3, "h": 4, "surface": "tile" }
  ],
  "openings": [
    { "kind": "door", "along": "y", "at": 5, "start": 1, "end": 2 },
    { "kind": "window", "along": "x", "at": 0, "start": 1.5, "end": 3.5 }
  ],
  "furniture": [
    { "kind": "sofa", "x": 1, "y": 3.1, "w": 2.2, "h": 0.9, "back": "bottom", "color": "#5b6b7a" },
    { "kind": "table", "x": 6, "y": 1.5, "w": 1.2, "h": 1.2, "round": true }
  ],
  "spots": { "light.kitchen_ceiling": { "x": 6.5, "y": 2 } },
  "named": [{ "name": "Floor Lamp", "x": 0.5, "y": 0.5 }]
}
```

- `north`: the compass direction of the map's top edge, in degrees. 0 if the top is north, 90 east, 180 south, 270 west.
- `floors`: their names, from the lowest up. Everything else can have a `floor`, counted from 0, which is also the default.
- `rooms`: rectangles. Use the names from Home Assistant, so that a tap opens the room's devices. A room of another shape is several rectangles with the same name, and all but one have `"is_part": true`. A porch or patio has `"is_outside": true`. `surface` is `wood`, `carpet` or `tile`.
- `openings`: gaps in a wall that runs `along` x or y. `at` is where that wall is on the other axis, and `start` to `end` is the gap. `kind` is `door`, `window`, `outer_door`, `glass_door`, `garage_door` or `counter` (a half wall).
- `furniture`: what stands in the rooms. `kind` is `bed`, `sofa`, `chair`, `table`, `desk`, `tv`, `mediawall` (a TV in a wall of shelves), `cabinet` (drawers), `shelf` (books), `rack` (open shelves with boxes), `cupboard` (tall, with doors), `display` (tall, with glass doors), `clothes` (a rail in a closet), `counter`, `sink`, `stove`, `fridge`, `washer`, `toilet`, `bath`, `shower`, `plant`, `tree`, `rug`, or `box` for anything else. `x`, `y`, `w` and `h` are the space it takes on the floor. `back` is the side against the wall: `top`, `right`, `bottom` or `left` as the plan is drawn, `top` if left out. The rest is optional: `height`, `color` as a hex color, `bottom` for the height above the floor, and `"round": true` for a round table.
- `spots`: where devices are, by entity id. `named` does the same by the name in Home Assistant, for whoever draws the map without knowing the ids. Names that don't match exactly one device are listed after pasting.
