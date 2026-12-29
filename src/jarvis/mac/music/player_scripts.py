"""The scripts of Music as a player: its state, its own actions and its settings."""

STATE_MUSIC = """on run argv
  tell application id "com.apple.Music"
    set s to player state as text
    if s is "stopped" then return s
    return s & tab & (name of current track) & tab & (artist of current track) & tab & ¬
      (album of current track) & tab & (player position as text) & tab & ¬
      ((duration of current track) as text)
  end tell
end run"""
MUSIC_ACT = """on run argv
  tell application id "com.apple.Music"
    if (item 1 of argv) is "stop" then
      stop
    else if (item 1 of argv) is "resume" then
      resume
    else if (item 1 of argv) is "rewind" then
      rewind
    else if (item 1 of argv) is "fast_forward" then
      fast forward
    else if (item 1 of argv) is "back_track" then
      back track
    end if
  end tell
end run"""
MUSIC_ONLY = ("stop", "resume", "rewind", "fast_forward", "back_track")
SETTINGS_MUSIC = """function run(a){const app=Application("com.apple.Music");
const s=JSON.parse(a[0]);
if(s.volume!==null)app.soundVolume=s.volume;
if(s.shuffle!==null)app.shuffleEnabled=s.shuffle;
if(s.repeat!==null)app.songRepeat=s.repeat;
if(s.position!==null)app.playerPosition=s.position;
if(s.mute!==null)app.mute=s.mute;
return "ok"}"""
