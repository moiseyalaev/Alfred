import { useState } from 'react'
import { Clapperboard, Clock, Lightbulb, LightbulbOff, Lock, LockOpen, MapPin, Power, Sparkles, Thermometer, X } from 'lucide-react'
import { isActive, isEntry, isSwitch, nameIn, roomOfScene, summarize } from '../hooks/deviceControls'
import { weatherText } from '../hooks/weather'
import ActionConfirm from './ActionConfirm'
import Activity from './Activity'
import Conversation from './Conversation'
import DeviceTile from './DeviceTile'
import ForNow from './ForNow'
import HomePicture, { AboutMap } from './HomePicture'
import styles from './PhoneHome.module.css'

const isPowered = (device) => isSwitch(device) || device.kind === 'media_player'

const Tiles = ({ children }) => <div className={styles.tiles}>{children}</div>

function SceneButtons({ scenes, title, onPress }) {
  return (
    <div className={styles.scenes}>
      {scenes.map(scene => (
        <button key={scene.id} type="button" className={styles.scene} onClick={() => onPress([scene.id], 'turn_on')}>
          {nameIn(title, scene.name)}
        </button>
      ))}
    </div>
  )
}

/**
 * The home screen on a phone. The whole house is in view; a tap on a room, or on one of the
 * shortcuts below it, opens a panel under the house, which makes room for it.
 */
export default function PhoneHome({ home, homeMap, onAsk, isAdmin, talk, onCloseTalk, onOpenChat, input }) {
  const { rooms, scenes, forNow, weather, asking, answer, press } = home
  const [open, setOpen] = useState(null) // a shortcut's id, or { room }
  const toggle = (next) => {
    const isSame = next.room === undefined ? next === open : next.room === open?.room
    setOpen(isSame && !talk ? null : next)
    onCloseTalk()
  }

  // On the map, a tap on a device opens its room, and while editing a room stays chosen
  const pickOnMap = (name, isDevice) => {
    if (homeMap.note) homeMap.openNote(homeMap.note.id)
    if (isDevice || homeMap.isEditing) setOpen({ room: name })
    else toggle({ room: name })
    onCloseTalk()
  }

  const devices = rooms?.flatMap(room => room.devices.map(device => ({ device, room: room.name }))) ?? []
  const on = devices.filter(({ device }) => isPowered(device) && isActive(device))
  const doors = devices.filter(({ device }) => isEntry(device))
  const thermostats = devices.filter(({ device }) => device.kind === 'climate')
  const warmRooms = rooms?.filter(r => r.temperature !== null) ?? []
  const tips = forNow.filter(row => row.is_tip).length
  const { isOpen, warmth } = summarize(rooms ?? [])

  const shortcuts = [
    { id: 'on', icon: on.length ? Lightbulb : Power, label: on.length ? `${on.length} on` : 'All off', tone: on.length && styles.lit },
    doors.length > 0 && { id: 'doors', icon: isOpen ? LockOpen : Lock, label: isOpen ? 'Open' : 'Locked', tone: isOpen ? styles.open : styles.safe },
    (warmRooms.length > 0 || thermostats.length > 0 || weather) && { id: 'climate', icon: Thermometer, label: warmth?.split(' ')[0] ?? 'Climate' },
    isAdmin
      ? { id: 'now', icon: Sparkles, label: tips ? `${tips} ${tips === 1 ? 'tip' : 'tips'}` : 'For now', tone: tips && styles.lit }
      : scenes.length > 0 && { id: 'scenes', icon: Clapperboard, label: 'Scenes' },
    homeMap.isOn && { id: 'map', icon: MapPin, label: 'Map', tone: homeMap.notes.some(n => n.isProblem) && styles.open },
    isAdmin && { id: 'recent', icon: Clock, label: 'Recent' },
  ].filter(Boolean)

  const room = open?.room === undefined ? null : rooms?.find(r => r.name === open.room)
  const lightsOff = (lights) => lights.length > 1 && (
    <button type="button" className={styles.allOff} onClick={() => press(lights.map(d => d.id), 'turn_off')}>
      <LightbulbOff size={15} aria-hidden="true" /> Lights off
    </button>
  )
  const litOf = (list) => list.filter(d => d.kind === 'light' && d.may_use && isActive(d))
  const tiles = (list) => list.map(({ device, room }) => (
    <DeviceTile key={device.id} device={device} name={device.name.toLowerCase().includes(room.toLowerCase()) ? device.name : `${room} ${device.name}`} onPress={press} />
  ))

  const panels = {
    on: () => ({
      title: on.length ? 'On now' : 'Nothing is on',
      action: lightsOff(litOf(on.map(o => o.device))),
      body: <Tiles>{tiles(on)}</Tiles>,
    }),
    doors: () => ({ title: 'Locks and doors', body: <Tiles>{tiles(doors)}</Tiles> }),
    climate: () => ({
      title: 'Climate',
      body: (
        <>
          {weather && (
            <p className={styles.outside}>
              {weather.temperature !== null && `${Math.round(weather.temperature)}° outside, `}{weatherText(weather.condition).toLowerCase()}
              {weather.wind_speed !== null && `, wind ${Math.round(weather.wind_speed)} ${weather.wind_unit ?? ''}`}
            </p>
          )}
          <Tiles>{tiles(thermostats)}</Tiles>
          <div className={styles.warmth}>
            {warmRooms.map(r => (
              <button key={r.name} type="button" className={styles.scene} onClick={() => toggle({ room: r.name })}>{r.name} <b>{r.temperature}°</b></button>
            ))}
          </div>
        </>
      ),
    }),
    now: () => ({
      title: 'For now',
      body: (
        <>
          {forNow.length > 0 ? <ForNow rows={forNow} onPress={press} /> : <p className={styles.outside}>Nothing to do right now.</p>}
          {scenes.length > 0 && <h3 className={styles.group}>Your scenes</h3>}
          <SceneButtons scenes={scenes} title="" onPress={press} />
        </>
      ),
    }),
    scenes: () => ({ title: 'Scenes', body: <SceneButtons scenes={scenes} title="" onPress={press} /> }),
    map: () => ({ title: 'On the map', body: <AboutMap home={homeMap} onAsk={onAsk} isNarrow /> }),
    recent: () => ({ title: 'What just happened', body: <Activity changes={home.changes} hasTitle={false} /> }),
  }
  const roomPanel = () => {
    const own = room.name ? scenes.filter(s => roomOfScene(s, rooms) === room.name) : []
    return {
      title: room.name || 'Other devices',
      note: room.temperature !== null && `${room.temperature}°`,
      action: lightsOff(litOf(room.devices)),
      body: (
        <>
          {room.devices.length === 0 && <p className={styles.note}>Only sensors in here.</p>}
          <Tiles>{room.devices.map(d => <DeviceTile key={d.id} device={d} name={nameIn(room.name, d.name)} onPress={press} />)}</Tiles>
          {own.length > 0 && <SceneButtons scenes={own} title={room.name} onPress={press} />}
        </>
      ),
    }
  }
  const isEditing = homeMap.isOn && homeMap.isEditing
  const editor = () => ({ title: 'Edit the map', body: <AboutMap home={homeMap} selected={room?.name} onPress={press} isNarrow /> })
  const close = () => {
    setOpen(null)
    if (isEditing) homeMap.edit(false)
    else if (homeMap.note) homeMap.openNote(homeMap.note.id)
  }
  const panel = talk ? null : isEditing ? editor() : room ? roomPanel() : panels[open]?.()
  const error = home.pressError || home.readError

  return (
    <div className={styles.view}>
      <div className={styles.house}>
        {rooms?.length > 0 && (
          <HomePicture onPress={press} home={homeMap} isAdmin={isAdmin} rooms={rooms} selected={talk ? null : room?.name} onSelect={pickOnMap} isNarrow isNight={home.isNight} weather={weather} />
        )}
        {rooms?.length === 0 && <p className={styles.empty}>There are no lights, switches or other devices in Home Assistant yet.</p>}
        {!rooms && error && <p className={styles.empty}>{error}</p>}
      </div>

      {rooms && error && <p className={styles.error} role="alert">{error}</p>}
      {asking && <div className={styles.asking}><ActionConfirm key={asking.id} actions={[asking.text]} byVoiceAt={asking.by_voice_at} onAnswer={answer} /></div>}
      {talk && <Conversation talk={talk} onOpenChat={onOpenChat} onClose={onCloseTalk} />}
      {panel && (
        <section className={styles.panel} aria-label={panel.title}>
          <div className={styles.panelHeader}>
            <h2 className={styles.title}>{panel.title}</h2>
            {panel.note && <span className={styles.note}>{panel.note}</span>}
            <span className={styles.actions}>
              {panel.action}
              <button type="button" className={styles.close} onClick={close} aria-label="Close"><X size={20} /></button>
            </span>
          </div>
          <div key={panel.title} className={styles.body}>{panel.body}</div>
        </section>
      )}

      {rooms?.length > 0 && (
        <div className={styles.shortcuts} role="group" aria-label="Shortcuts">
          {shortcuts.map(({ id, icon: Icon, label, tone }) => (
            <button key={id} type="button" className={styles.shortcut} aria-pressed={!talk && open === id} onClick={() => toggle(id)}>
              <Icon size={19} className={tone || ''} aria-hidden="true" /> {label}
            </button>
          ))}
        </div>
      )}
      {input}
    </div>
  )
}
