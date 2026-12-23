import json
import base64
import time

class PacketType:
    # Client -> Server
    AUTH_REQ = "AUTH_REQ"
    FRAME_DATA = "FRAME_DATA"
    HEARTBEAT = "HEARTBEAT"
    SHARE_STREAM_INPUT = "SHARE_STREAM_INPUT"
    PEER_SHARE_REQ = "PEER_SHARE_REQ"
    PEER_PROMPT_RESP = "PEER_PROMPT_RESP"
    
    # Server -> Client
    AUTH_RESP = "AUTH_RESP"
    REMOTE_INPUT = "REMOTE_INPUT"
    QUALITY_UPDATE = "QUALITY_UPDATE"
    DISCONNECT_CMD = "DISCONNECT_CMD"
    ALERT = "ALERT"
    SHARE_STREAM_START = "SHARE_STREAM_START"
    SHARE_STREAM_FRAME = "SHARE_STREAM_FRAME"
    SHARE_STREAM_STOP = "SHARE_STREAM_STOP"
    CLIENT_LIST_UPDATE = "CLIENT_LIST_UPDATE"
    PEER_PROMPT_REQ = "PEER_PROMPT_REQ"
    PEER_REQUEST_DECLINED = "PEER_REQUEST_DECLINED"
    PEER_REQUEST_RESOLVED = "PEER_REQUEST_RESOLVED"
    CURSOR_UPDATE = "CURSOR_UPDATE"
    CLIENT_STOP_SHARE_REQ = "CLIENT_STOP_SHARE_REQ"
    CLIENT_EXIT = "CLIENT_EXIT"  # Client -> Server: a person closed Overwatch
    SHARE_STATUS_UPDATE = "SHARE_STATUS_UPDATE"

class Protocol:
    @staticmethod
    def create_auth_request(client_name, hostname, ip_address, passcode):
        return json.dumps({
            "type": PacketType.AUTH_REQ,
            "client_name": client_name,
            "hostname": hostname,
            "ip_address": ip_address,
            "passcode": passcode,
            "timestamp": time.time()
        })

    @staticmethod
    def create_auth_response(success, message=""):
        return json.dumps({
            "type": PacketType.AUTH_RESP,
            "success": success,
            "message": message
        })

    @staticmethod
    def create_frame_packet(client_id, frame_bytes, fps, width, height, is_static=False, cursor_data=None):
        # Base64 encode image payload for json packet transport
        b64_data = base64.b64encode(frame_bytes).decode('utf-8')
        pkt = {
            "type": PacketType.FRAME_DATA,
            "client_id": client_id,
            "frame": b64_data,
            "fps": round(fps, 1),
            "width": width,
            "height": height,
            "is_static": is_static,
            "timestamp": time.time()
        }
        if cursor_data:
            pkt["cursor"] = cursor_data
        return json.dumps(pkt)

    @staticmethod
    def create_remote_input_packet(event_type, params):
        """
        event_type: 'mouse_move', 'mouse_click', 'mouse_scroll', 'key_press', 'key_release'
        params: dict of event data (e.g. x, y, button, key)
        """
        return json.dumps({
            "type": PacketType.REMOTE_INPUT,
            "event_type": event_type,
            "params": params,
            "timestamp": time.time()
        })

    @staticmethod
    def create_quality_update(preset_name, target_fps):
        return json.dumps({
            "type": PacketType.QUALITY_UPDATE,
            "preset": preset_name,
            "target_fps": target_fps
        })

    @staticmethod
    def create_alert_packet(image_b64=None):
        payload = {
            "type": PacketType.ALERT,
            "timestamp": time.time()
        }
        if image_b64:
            payload["image_b64"] = image_b64
        return json.dumps(payload)

    @staticmethod
    def create_share_start(session_id, source_id, source_name, allow_remote_control=True):
        return json.dumps({
            "type": PacketType.SHARE_STREAM_START,
            "session_id": session_id,
            "source_id": source_id,
            "source_name": source_name,
            "allow_remote_control": allow_remote_control,
            "timestamp": time.time()
        })

    @staticmethod
    def create_share_frame(session_id, source_id, frame_bytes, fps, width, height, is_static=False, cursor_data=None):
        b64_data = base64.b64encode(frame_bytes).decode('utf-8')
        pkt = {
            "type": PacketType.SHARE_STREAM_FRAME,
            "session_id": session_id,
            "source_id": source_id,
            "frame": b64_data,
            "fps": round(fps, 1),
            "width": width,
            "height": height,
            "is_static": is_static,
            "timestamp": time.time()
        }
        if cursor_data:
            pkt["cursor"] = cursor_data
        return json.dumps(pkt)

    @staticmethod
    def create_share_stop(session_id, source_id):
        return json.dumps({
            "type": PacketType.SHARE_STREAM_STOP,
            "session_id": session_id,
            "source_id": source_id,
            "timestamp": time.time()
        })

    @staticmethod
    def create_share_input(session_id, source_id, event_type, params):
        return json.dumps({
            "type": PacketType.SHARE_STREAM_INPUT,
            "session_id": session_id,
            "source_id": source_id,
            "event_type": event_type,
            "params": params,
            "timestamp": time.time()
        })

    @staticmethod
    def create_client_list_update(clients_list):
        return json.dumps({
            "type": PacketType.CLIENT_LIST_UPDATE,
            "clients": clients_list,
            "timestamp": time.time()
        })

    @staticmethod
    def create_peer_share_request(requester_id, requester_name, target_id, action_type="access_screen", allow_control=False):
        return json.dumps({
            "type": PacketType.PEER_SHARE_REQ,
            "allow_control": allow_control,
            "requester_id": requester_id,
            "requester_name": requester_name,
            "target_id": target_id,
            "action_type": action_type,
            "mode": action_type,
            "timestamp": time.time()
        })

    @staticmethod
    def create_peer_prompt_request(request_id, requester_id, requester_name, target_id, target_name, action_type="access_screen"):
        return json.dumps({
            "type": PacketType.PEER_PROMPT_REQ,
            "request_id": request_id,
            "requester_id": requester_id,
            "requester_name": requester_name,
            "target_id": target_id,
            "target_name": target_name,
            "action_type": action_type,
            "mode": action_type,
            "timestamp": time.time()
        })

    @staticmethod
    def create_peer_prompt_response(request_id, requester_id, target_id, accepted, action_type="access_screen", allow_control=False):
        return json.dumps({
            "type": PacketType.PEER_PROMPT_RESP,
            "allow_control": allow_control,
            "request_id": request_id,
            "requester_id": requester_id,
            "target_id": target_id,
            "accepted": accepted,
            "action_type": action_type,
            "mode": action_type,
            "timestamp": time.time()
        })

    @staticmethod
    def create_peer_request_declined(target_name, reason="Request was declined."):
        return json.dumps({
            "type": PacketType.PEER_REQUEST_DECLINED,
            "target_name": target_name,
            "reason": reason,
            "timestamp": time.time()
        })

    @staticmethod
    def create_peer_request_resolved(request_id):
        return json.dumps({
            "type": PacketType.PEER_REQUEST_RESOLVED,
            "request_id": request_id,
            "timestamp": time.time()
        })

    @staticmethod
    def create_cursor_update(source_id, cursor_id, hotspot_x, hotspot_y, cursor_png_b64=None):
        pkt = {
            "type": PacketType.CURSOR_UPDATE,
            "source_id": source_id,
            "cursor_id": cursor_id,
            "hotspot": [hotspot_x, hotspot_y],
            "timestamp": time.time()
        }
        if cursor_png_b64 is not None:
            pkt["cursor_png"] = cursor_png_b64
        return json.dumps(pkt)

    @staticmethod
    def create_client_exit():
        return json.dumps({"type": PacketType.CLIENT_EXIT, "timestamp": time.time()})

    @staticmethod
    def create_client_stop_share_request(client_id):
        return json.dumps({
            "type": PacketType.CLIENT_STOP_SHARE_REQ,
            "client_id": client_id,
            "timestamp": time.time()
        })

    @staticmethod
    def create_share_status_update(is_sharing, shared_with=None):
        return json.dumps({
            "type": PacketType.SHARE_STATUS_UPDATE,
            "is_sharing": is_sharing,
            "shared_with": shared_with or [],
            "timestamp": time.time()
        })

    @staticmethod
    def parse(raw_data):
        try:
            return json.loads(raw_data)
        except Exception:
            return None


def screen_point(params, screen):
    """Where a remote mouse event lands on this PC. x and y are fractions of the shared picture.
    screen is the captured monitor (left, top, width, height). The picture is often smaller than
    the monitor, so the size sent with the event is used only while the monitor is unknown."""
    screen = screen or {}
    width = screen.get("width") or params.get("screen_w", 1920)
    height = screen.get("height") or params.get("screen_h", 1080)
    x = min(width - 1, max(0, int(params.get("x", 0) * width)))
    y = min(height - 1, max(0, int(params.get("y", 0) * height)))
    return screen.get("left", 0) + x, screen.get("top", 0) + y
