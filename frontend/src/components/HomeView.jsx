import { useState } from 'react'
import { ChevronRight, Clapperboard, LightbulbOff, TriangleAlert } from 'lucide-react'
import { isActive, nameIn, roomOfScene } from '../hooks/deviceControls'
import ActionConfirm from './ActionConfirm'
import Activity from './Activity'
import Conversation from './Conversation'
import DeviceRow from './DeviceRow'
import ForNow from './ForNow'
import HomePicture, { AboutMap } from './HomePicture'
import styles from './HomeView.module.css'

const ROOM_KEY = 'home_room' // the room shown last

function startingRoom(rooms) {
  const lit = rooms.find(r => r.name && r.devices.some(d => d.kind === 'light' && isActive(d)))
  return (lit ?? rooms[0])?.name
}

/** The home screen on a computer: the house, the selected room's devices and what happened lately. */
export default function HomeView({ home, homeMap, onAsk, isAdmin, talk, onCloseTalk, onOpenChat, problems, onOpenWorkshop, input }) {
  const { rooms, scenes, forNow, asking, answer, press } = home

  const [picked, setPicked] = useState(() => localStorage.getItem(ROOM_KEY))
  if (rooms?.length > 0 && !rooms.some(r => r.name === picked)) setPicked(startingRoom(rooms))
  const room = rooms?.find(r => r.name === picked)
  const pick = (name) => {
    setPicked(name)
    localStorage.setItem(ROOM_KEY, name)
  }

  const lit = room?.devices.filter(d => d.kind === 'light' && d.may_use && isActive(d)) ?? []
  const error = home.pressError || home.readError

  // Only the selected room's and those for the whole home
  const shownScenes = scenes.filter(scene => ['', room?.name].includes(roomOfScene(scene, rooms ?? [])))

  return (
    <div className={styles.view}>
      <div className={styles.main}>
        <div className={styles.house}>
          {room && (
            <HomePicture onPress={press} home={homeMap} isAdmin={isAdmin} rooms={rooms} selected={room.name} onSelect={pick} isNight={home.isNight} weather={home.weather} />
          )}
          {rooms?.length === 0 && <p className={styles.empty}>There are no lights, switches or other devices in Home Assistant yet.</p>}
          {!rooms && error && <p className={styles.empty}>{error}</p>}
        </div>
        <div className={styles.ask}>
          {shownScenes.length > 0 && (
            <div className={styles.scenes} aria-label="Scenes">
              {shownScenes.map(scene => (
                <button key={scene.id} type="button" className={styles.scene} onClick={() => press([scene.id], 'turn_on')}>
                  <Clapperboard size={15} aria-hidden="true" /> {scene.name}
                </button>
              ))}
            </div>
          )}
          {input}
        </div>
      </div>

      <aside className={styles.side}>
        {talk && <Conversation talk={talk} onOpenChat={onOpenChat} onClose={onCloseTalk} />}
        {rooms && error && <p className={styles.error} role="alert">{error}</p>}
        {asking && <ActionConfirm key={asking.id} actions={[asking.text]} byVoiceAt={asking.by_voice_at} onAnswer={answer} />}
        {homeMap.isOn && (
          <section className={styles.now}>
            <h2 className={styles.heading}>{homeMap.isEditing ? 'Edit the map' : 'On the map'}</h2>
            <AboutMap home={homeMap} selected={room?.name} onPress={press} onAsk={onAsk} />
          </section>
        )}
        {isAdmin && forNow.length > 0 && (
          <section className={styles.now}>
            <h2 className={styles.heading}>For now</h2>
            <ForNow rows={forNow} onPress={press} />
          </section>
        )}
        {room && !homeMap.isEditing && (
          <section>
            <div className={styles.roomHeader}>
              <h2 className={styles.roomName}>{room.name || 'Other devices'}</h2>
              {room.temperature !== null && <span className={styles.note}>{room.temperature}°</span>}
              {lit.length > 1 && (
                <button type="button" className={styles.allOff} onClick={() => press(lit.map(d => d.id), 'turn_off')}>
                  <LightbulbOff size={15} aria-hidden="true" /> Lights off
                </button>
              )}
            </div>
            {room.devices.length === 0 && <p className={styles.note}>Only sensors in here.</p>}
            {room.devices.map(device => (
              <DeviceRow key={device.id} device={device} name={nameIn(room.name, device.name)} onPress={press} />
            ))}
          </section>
        )}
        {problems > 0 && (
          <button type="button" className={styles.attention} onClick={onOpenWorkshop}>
            <TriangleAlert size={18} aria-hidden="true" />
            <span>{problems === 1 ? '1 automation needs a look' : `${problems} automations need a look`}</span>
            <ChevronRight size={18} aria-hidden="true" />
          </button>
        )}
        {isAdmin && rooms && <Activity changes={home.changes} />}
      </aside>
    </div>
  )
}
