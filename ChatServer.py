import socket
import threading
import json
import struct
import time
from datetime import datetime

# ================= CONFIG =================
MAX_MSG_SIZE = 65536 # Maximum allowed message size in bytes; this helps prevent abuse by limiting how large a message can be sent to the server, which can help protect against certain types of attacks (like buffer overflow or denial of service)
HEARTBEAT_TIMEOUT = 30 # Time in seconds after which a client is considered disconnected if no messages (including heartbeats) are received; this helps the server clean up resources for clients that have disconnected unexpectedly (like due to network issues or crashes) without relying solely on the client to send a disconnect message

# ================= GLOBAL STATE =================
# clients: A dictionary mapping client sockets to their information (nickname, client ID, current room, and last seen timestamp); this allows the server to keep track of all connected clients and their state
clients = {}  # sock -> {nickname, clientID, room, last_seen}
# nicknames: A set of all currently used nicknames; this helps the server enforce unique nicknames for clients and quickly check if a nickname is already taken during registration or nickname changes
nicknames = set()
# rooms: A dictionary mapping room names to sets of client sockets that are currently in those rooms; this allows the server to manage which clients are in which rooms and facilitate broadcasting messages to all clients in a room
rooms = {"lobby": set()}
# room_history: A dictionary mapping room names to lists of recent messages in those rooms; this allows the server to maintain a history of messages for each room and send that history to clients when they join a room, providing context for ongoing conversations
room_history = {"lobby": []}

# lock: A threading lock to synchronize access to shared data structures (like clients, nicknames, rooms, and room_history) across multiple threads
lock = threading.Lock()


# ================= UTIL =================
# now(): A utility function that returns the current date and time as a formatted string; this is used for timestamping messages and logging events in the server, providing a consistent format for all timestamps
def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# send_msg(sock, msg_dict): A utility function to send a message (as a dictionary) to a client socket; it serializes the message to JSON, encodes it to bytes, and sends it with a length prefix; if sending fails (like if the client has disconnected), it calls the disconnect function to clean up resources for that client
def send_msg(sock, msg_dict):
    try:
        data = json.dumps(msg_dict).encode('utf-8')
        length = struct.pack('!I', len(data))
        sock.sendall(length + data)
    except:
        disconnect(sock)

# recvall(sock, n): A utility function to receive exactly n bytes from a socket; it repeatedly calls recv until it has received the requested number of bytes or the connection is closed; this is used to read the length prefix and message data when receiving messages from clients
def recvall(sock, n):
    data = b''
    while len(data) < n:
        packet = sock.recv(n - len(data))
        if not packet:
            return None
        data += packet
    return data

# recv_msg(sock): A utility function to receive a message from a client socket; it first reads the 4-byte length prefix to determine the size of the incoming message, then reads the message data, decodes it from JSON, and returns it as a dictionary; if any step fails (like if the client has disconnected or sends an invalid message), it returns None
def recv_msg(sock):
    try:
        raw_len = recvall(sock, 4)
        if not raw_len:
            return None

        msg_len = struct.unpack('!I', raw_len)[0]

        if msg_len <= 0 or msg_len > MAX_MSG_SIZE:
            return None

        data = recvall(sock, msg_len)
        if not data:
            return None

        return json.loads(data.decode('utf-8'))
    except:
        return None


# ================= HISTORY =================
# add_history(room, msg): A utility function to add a message to the history of a room; it appends the message to the list of messages for that room in room_history, and if the history exceeds 20 messages, it removes the oldest message; this helps maintain a recent history of messages for each room without consuming too much memory
def add_history(room, msg):
    room_history.setdefault(room, [])
    room_history[room].append(msg)

    if len(room_history[room]) > 20:
        room_history[room].pop(0)

# send_history(sock, room): A utility function to send the message history of a room to a client socket; it retrieves the history for the specified room from room_history and sends it as a message of type "history" to the client; this is typically called when a client joins a room to provide them with recent context for the conversation in that room
def send_history(sock, room):
    history = room_history.get(room, [])
    msg = {
        "type": "history",
        "room": room,
        "messages": history,
        "timestamp": now()
    }
    send_msg(sock, msg)

    print(f"HistoryDelivered: Room:{room}, To:{clients[sock]['nickname']}, Count:{len(history)}")


# ================= BROADCAST =================
# broadcast(room, sender_sock, message_dict): A utility function to broadcast a message to all clients in a specified room except the sender; it iterates through the set of client sockets in the specified room from the rooms dictionary, and for each socket that is not the sender, it sends the message using send_msg; it also keeps track of the nicknames of the recipients for logging purposes; after broadcasting, it logs which clients received the message or if no clients received it
def broadcast(room, sender_sock, message_dict):
    recipients = []

    for sock in list(rooms.get(room, [])):
        if sock != sender_sock:
            send_msg(sock, message_dict)
            recipients.append(clients[sock]["nickname"])

    if recipients:
        print(f"Delivered(Room={room}): {', '.join(recipients)}")
    else:
        print(f"Delivered(Room={room}): (none)")


# ================= DISCONNECT =================
# disconnect(sock): A utility function to disconnect a client socket from the server; it first checks if the socket is in the clients dictionary, and if so, it retrieves the client's nickname and current room; it then removes the client from the room's set of sockets in rooms, removes the client's nickname from the nicknames set, and deletes the client's entry from the clients dictionary; it logs that the client has disconnected and then attempts to close the socket; this function is called when a client disconnects gracefully (like by sending a disconnect message) or when an error occurs while sending or receiving messages (like if the client has disconnected unexpectedly)
def disconnect(sock):
    with lock:
        if sock not in clients:
            return

        nickname = clients[sock]["nickname"]
        room = clients[sock]["room"]

        # remove from room
        if room in rooms:
            rooms[room].discard(sock)

        nicknames.discard(nickname)
        del clients[sock]

    print(f"{now()} :: {nickname}: disconnected.")

    try:
        sock.close()
    except:
        pass


# ================= COMMANDS =================
# handle_command(sock, msg): A utility function to handle commands sent by clients; it parses the text of the message to determine which command is being invoked (like /join, /leave, /rooms, /who, /msg, /nick, or /disconnect) and performs the appropriate actions for each command; it also sends responses back to the client and logs relevant events; this function is called when a client sends a message that starts with a "/" to indicate that it is a command rather than a regular chat message
def handle_command(sock, msg):
    text = msg["text"]
    parts = text.split()

    if not parts:
        return

    cmd = parts[0]

    if cmd == "/join" and len(parts) == 2:
        new_room = parts[1]

        if not (1 <= len(new_room) <= 20) or not new_room.replace("_", "").replace("-", "").isalnum():
            send_msg(sock, {"type": "error", "message": "Invalid room name", "timestamp": now()})
            return

        with lock:
            old_room = clients[sock]["room"]

            if old_room == new_room:
                return

            rooms.setdefault(new_room, set())
            room_history.setdefault(new_room, [])

            rooms[old_room].discard(sock)
            rooms[new_room].add(sock)
            clients[sock]["room"] = new_room

        print(f"{now()} :: {clients[sock]['nickname']}: joined room {new_room}.")

        send_msg(sock, {"type": "system", "message": f"joined room {new_room}", "timestamp": now()})
        send_history(sock, new_room)

    elif cmd == "/leave":
        handle_command(sock, {"text": "/join lobby"})

    elif cmd == "/rooms":
        active = [r for r in rooms if len(rooms[r]) > 0]
        send_msg(sock, {"type": "system", "message": "Rooms: " + ", ".join(active), "timestamp": now()})

    elif cmd == "/who" and len(parts) == 2:
        room = parts[1]
        if room not in rooms:
            send_msg(sock, {"type": "error", "message": "Room does not exist", "timestamp": now()})
            return

        users = [clients[s]["nickname"] for s in rooms[room]]
        send_msg(sock, {"type": "system", "message": f"{room}: " + ", ".join(users), "timestamp": now()})

    elif cmd == "/msg" and len(parts) >= 3:
        target = parts[1]
        text_msg = " ".join(parts[2:])

        target_sock = None
        for s in clients:
            if clients[s]["nickname"] == target:
                target_sock = s
                break

        if not target_sock:
            send_msg(sock, {"type": "error", "message": "User not found", "timestamp": now()})
            return

        pm = {
            "type": "pm",
            "from": clients[sock]["nickname"],
            "text": text_msg,
            "timestamp": now()
        }

        send_msg(target_sock, pm)

        print(f"PrivateDelivered: From:{clients[sock]['nickname']}, To:{target}, Date/Time:{now()}, Msg-Size:{len(text_msg)}")

    elif cmd == "/nick" and len(parts) == 2:
        newnick = parts[1]

        with lock:
            if newnick in nicknames:
                send_msg(sock, {"type": "error", "message": "Nickname already in use", "timestamp": now()})
                return

            old = clients[sock]["nickname"]
            nicknames.remove(old)
            nicknames.add(newnick)
            clients[sock]["nickname"] = newnick

        print(f"{now()} :: {old}: changed nickname to {newnick}.")

    elif cmd == "/disconnect":
        disconnect(sock)

    else:
        send_msg(sock, {"type": "error", "message": "Invalid command", "timestamp": now()})


# ================= MESSAGE PROCESS =================
# process_message(sock, msg, addr): A utility function to process a message received from a client; it first updates the client's last seen timestamp, then checks the type of the message (like "text", "ping", or "disconnect") and performs the appropriate actions for each type; for text messages, it checks if the message is a command (starting with "/") and handles it accordingly, or if it's a regular chat message, it broadcasts it to other clients in the same room and adds it to the room's history; for ping messages, it simply updates the last seen timestamp; for disconnect messages, it calls the disconnect function to clean up resources for that client
def process_message(sock, msg, addr):
    clients[sock]["last_seen"] = time.time()

    if msg["type"] == "text":
        nickname = clients[sock]["nickname"]
        room = clients[sock]["room"]
        text = msg["text"]

        print(f"Received: IP:{addr[0]}, Port:{addr[1]}, Client-Nickname:{nickname}, "
              f"ClientID:{clients[sock]['clientID']}, Room:{room}, Date/Time:{now()}, Msg-Size:{len(text)}")

        if text.startswith("/"):
            handle_command(sock, msg)
        else:
            chat_msg = {
                "type": "deliver",
                "room": room,
                "from": nickname,
                "text": text,
                "timestamp": now()
            }

            add_history(room, {"from": nickname, "text": text, "timestamp": now()})
            broadcast(room, sock, chat_msg)

    elif msg["type"] == "ping":
        pass

    elif msg["type"] == "disconnect":
        disconnect(sock)


# ================= CLIENT THREAD =================
# handle_client(sock, addr): The main function that runs in a separate thread for each connected client; it first waits for the client to send a registration message to register their nickname and client ID, and if registration is successful, it adds the client to the lobby room and sends them an acknowledgment; then it enters a loop to continuously receive messages from the client and process them using process_message; if any step fails (like if the client disconnects or sends an invalid message), it breaks the loop and calls disconnect to clean up resources for that client
def handle_client(sock, addr):
    try:
        reg = recv_msg(sock)
        if not reg or reg["type"] != "register":
            sock.close()
            return

        nickname = reg["nickname"]
        clientID = reg["clientID"]

        with lock:
            if nickname in nicknames:
                send_msg(sock, {"type": "error", "message": "Nickname already in use", "timestamp": now()})
                sock.close()
                return

            nicknames.add(nickname)
            clients[sock] = {
                "nickname": nickname,
                "clientID": clientID,
                "room": "lobby",
                "last_seen": time.time()
            }
            rooms["lobby"].add(sock)

        print(f"{now()} :: {nickname}: connected. (ClientID={clientID})")
        print(f"{now()} :: {nickname}: joined room lobby.")

        send_msg(sock, {"type": "ok", "message": "registered", "room": "lobby", "timestamp": now()})

        while True:
            msg = recv_msg(sock)
            if not msg:
                break
            process_message(sock, msg, addr)

    finally:
        disconnect(sock)


# ================= TIMEOUT MONITOR =================
# monitor_timeouts(): A function that runs in a separate thread to monitor client connections for timeouts; it sleeps for a short interval (like 5 seconds) and then checks the last seen timestamp of each client in the clients dictionary; if the current time minus the last seen time exceeds the HEARTBEAT_TIMEOUT, it calls disconnect for that client to clean up resources; this helps ensure that clients that have disconnected unexpectedly (like due to network issues or crashes) are eventually cleaned up by the server even if they don't send a disconnect message
def monitor_timeouts():
    while True:
        time.sleep(5)
        now_t = time.time()

        for sock in list(clients.keys()):
            if now_t - clients[sock]["last_seen"] > HEARTBEAT_TIMEOUT:
                disconnect(sock)


# ================= MAIN =================
# main(): The main function that starts the chat server; it first parses command line arguments to get the port number, then creates a server socket, binds it to the specified port, and starts listening for incoming connections; it also starts the monitor_timeouts thread to handle client timeouts; then it enters a loop to accept incoming client connections, and for each accepted connection, it starts a new thread to handle that client using the handle_client function
def main():
    import sys

    if len(sys.argv) != 2:
        print("ERR - arg 1")
        return

    try:
        port = int(sys.argv[1])
        if port <= 0 or port >= 65536:
            raise ValueError
    except:
        print("ERR - arg 1")
        return

    try:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("0.0.0.0", port))
        server.listen()
    except:
        print(f"ERR - cannot create ChatServer socket using port number {port}")
        return

    ip = socket.gethostbyname(socket.gethostname())
    print(f"ChatServer started with server IP: {ip}, port: {port}, Date/Time: {now()}")

    threading.Thread(target=monitor_timeouts, daemon=True).start()

    while True:
        client_sock, addr = server.accept()
        threading.Thread(target=handle_client, args=(client_sock, addr), daemon=True).start()


if __name__ == "__main__":
    main()