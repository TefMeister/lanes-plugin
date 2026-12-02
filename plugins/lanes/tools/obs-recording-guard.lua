--[[ recording-guard.lua - stops an OBS recording before it can fill a drive (2026-11-26).

Why: on 2026-11-24 a test recording was left running after its game crashed; it ran 12 hours, wrote a 50 GB file
and filled C:. Nothing in OBS itself limits a recording, so this script does, for EVERY recording (by hand or by a tool):

  * FREE-SPACE FLOOR: every 10 s while recording, if the drive the recording goes to has less free space than the
    floor, the recording is stopped. A recording started while the drive is already under the floor stops at once.
  * LONGEST RECORDING: a recording that has run longer than the limit is stopped, and for the next 5 minutes any new
    recording is stopped at once (so a watchdog that restarts recordings cannot simply keep it going).

Both limits are set in OBS: Tools -> Scripts -> recording-guard.lua (0 turns that limit off).
Every stop is written to the OBS log and to %LOCALAPPDATA%\obs-recording-guard.log. The time and reason of the last
stop also go to %LOCALAPPDATA%\obs-recording-guard.stop, so other tools (Lanes' obs-rec.py guard) can see that the
stop was on purpose and not restart the recording.
]]
obs = obslua
local ffi = require("ffi")
ffi.cdef [[
int GetDiskFreeSpaceExA(const char* dir, uint64_t* freeAvail, uint64_t* total, uint64_t* totalFree);
]]
local k32 = ffi.load("kernel32")

local CHECK_MS = 10000          -- how often a running recording is looked at
local COOLDOWN_S = 300          -- after a length stop, new recordings are refused this long
local RETRY_STOP_S = 30         -- a stop that did not take is asked again after this long
local HERE = os.getenv("LOCALAPPDATA") or "."
local LOG = HERE .. "\\obs-recording-guard.log"
local STOP_MARK = HERE .. "\\obs-recording-guard.stop"

local min_free_gb = 20
local max_minutes = 180
local started_at = nil          -- os.time() the running recording started
local stop_asked_at = nil       -- os.time() this script last asked OBS to stop
local block_until = 0           -- before this os.time(), new recordings are stopped at once

local function note(msg)
    obs.script_log(obs.LOG_WARNING, "[recording-guard] " .. msg)
    local f = io.open(LOG, "a")
    if f then f:write(os.date("%Y-%m-%d %H:%M:%S") .. "  " .. msg .. "\n"); f:close() end
end

local function record_path()
    local ok, p = pcall(obs.obs_frontend_get_current_record_output_path)
    if ok and type(p) == "string" and p ~= "" then return p end
    local cok, cfg = pcall(obs.obs_frontend_get_profile_config)
    if not cok or cfg == nil then return nil end
    if obs.config_get_string(cfg, "Output", "Mode") == "Advanced" then
        if obs.config_get_string(cfg, "AdvOut", "RecType") == "FFmpeg" then
            return obs.config_get_string(cfg, "AdvOut", "FFFilePath")
        end
        return obs.config_get_string(cfg, "AdvOut", "RecFilePath")
    end
    return obs.config_get_string(cfg, "SimpleOutput", "FilePath")
end

-- free GB on the drive of `path`, and the drive ("D:"); nil when it cannot be told (e.g. a network path)
local function free_gb(path)
    if type(path) ~= "string" then return nil end
    local d = path:match("^(%a):")
    if not d then return nil end
    local fa = ffi.new("uint64_t[1]")
    if k32.GetDiskFreeSpaceExA(d .. ":\\", fa, nil, nil) == 0 then return nil end
    return tonumber(fa[0]) / 1073741824, d:upper() .. ":"
end

local function guard_stop(why, block_s)
    local now = os.time()
    if stop_asked_at and now - stop_asked_at < RETRY_STOP_S then return end
    stop_asked_at = now
    if block_s and block_s > 0 then block_until = math.max(block_until, now + block_s) end
    note("STOPPED the recording: " .. why)
    local f = io.open(STOP_MARK, "w")
    if f then f:write(string.format("%d\t%s\n", now, why)); f:close() end
    obs.obs_frontend_recording_stop()
end

local function check()
    if not obs.obs_frontend_recording_active() then return end
    local now = os.time()
    if now < block_until then
        guard_stop("a new recording started within " .. math.floor(COOLDOWN_S / 60) .. " min of a length stop", 0)
        return
    end
    if min_free_gb > 0 then
        local gb, drive = free_gb(record_path())
        if gb and gb < min_free_gb then
            guard_stop(string.format("only %.1f GB free on %s (floor %d GB)", gb, drive, min_free_gb), 0)
            return
        end
    end
    if max_minutes > 0 and started_at and now - started_at >= max_minutes * 60 then
        guard_stop(string.format("it ran %d min (limit %d min)", math.floor((now - started_at) / 60), max_minutes), COOLDOWN_S)
    end
end

-- the first look at a new recording runs a moment after it starts (never inside OBS's own start handling)
local function first_look()
    obs.remove_current_callback()
    check()
end

local function on_event(event)
    if event == obs.OBS_FRONTEND_EVENT_RECORDING_STARTED then
        started_at, stop_asked_at = os.time(), nil
        obs.timer_add(first_look, 200)
    elseif event == obs.OBS_FRONTEND_EVENT_RECORDING_STOPPED then
        started_at, stop_asked_at = nil, nil
    end
end

function script_description()
    return "<b>Recording guard</b><br>Stops any recording when the drive it records to gets low on space, " ..
           "or when it has run too long. 0 turns a limit off. Log: %LOCALAPPDATA%\\obs-recording-guard.log"
end

function script_properties()
    local p = obs.obs_properties_create()
    obs.obs_properties_add_int(p, "min_free_gb", "Stop when free space is under (GB)", 0, 10000, 1)
    obs.obs_properties_add_int(p, "max_minutes", "Stop a recording after (minutes)", 0, 100000, 10)
    return p
end

function script_defaults(s)
    obs.obs_data_set_default_int(s, "min_free_gb", 20)
    obs.obs_data_set_default_int(s, "max_minutes", 180)
end

function script_update(s)
    min_free_gb = obs.obs_data_get_int(s, "min_free_gb")
    max_minutes = obs.obs_data_get_int(s, "max_minutes")
end

function script_load(s)
    script_update(s)
    obs.obs_frontend_add_event_callback(on_event)
    if obs.obs_frontend_recording_active() then started_at = os.time() end
    obs.timer_add(check, CHECK_MS)
    note(string.format("loaded: floor %d GB free, longest recording %d min", min_free_gb, max_minutes))
end

function script_unload()
    obs.timer_remove(check)
end
