import socket
import threading
import json
import struct
import time
import sys
from datetime import datetime

# ================= CONFIG =================
HEARTBEAT_INTERVAL = 10
MAX_MSG_SIZE = 65536

# ================= GLOBAL =================
running = True
current_room = "lobby"

stats = {
    "start": None,
    "end": None,
    "rooms_joined": 1,
    "chat_sent": 0,
    "chat_rcv": 0,
    "pm_sent": 0,
    "pm_rcv": 0,
    "char_sent": 0,
    "char_rcv": 0
}

nickname = ""
clientID = ""


# ================= UTIL =================
def now():
    # Return example: "2026-04-07 14:22:01"
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def send_msg(sock, msg_dict):
    try:
        data = json.dumps(msg_dict).encode('utf-8') # Convert dict to JSON string, then to bytes
        length = struct.pack('!I', len(data)) # Pack length as 4-byte unsigned int in network byte order (Big Endian)
        sock.sendall(length + data) # Send length prefix followed by data
    except:
        stop_client() # If sending fails, assume the connection is lost and stop the client


def recvall(sock, n):
    data = b''
    while len(data) < n:
        packet = sock.recv(n - len(data))
        if not packet:
            return None
        data += packet
    return data


def recv_msg(sock):
    try:
        raw_len = recvall(sock, 4) # First read the 4-byte length prefix
        if not raw_len: # If connection is closed or error occurs, return None
            return None

        msg_len = struct.unpack('!I', raw_len)[0] # Unpack the length prefix to get the message length

        if msg_len <= 0 or msg_len > MAX_MSG_SIZE: # If length is invalid, return None
            return None

        data = recvall(sock, msg_len) # Read the actual message data based on the length
        if not data: # If connection is closed or error occurs while reading message data, return None
            return None

        return json.loads(data.decode('utf-8')) # Decode bytes to string, then parse JSON to dict
    except:
        return None # If receiving fails, assume the connection is lost and return None


# ================= STOP =================
def stop_client():
    global running # Set running to False to signal threads to stop
    running = False


# ================= SEND TEXT =================
def send_text(sock, text):
    global stats # Update stats for characters sent and message counts

    msg = { # Construct the message dictionary to send to the server
        "type": "text",
        "room": current_room,
        "nickname": nickname,
        "clientID": clientID,
        "text": text,
        "timestamp": now()
    }

    send_msg(sock, msg) # Send the message to the server

    stats["char_sent"] += len(text) # Update character count for sent messages

    if text.startswith("/msg"): # If the message is a private message (starts with "/msg"), update PM sent count
        stats["pm_sent"] += 1
    elif not text.startswith("/"): # If the message is a regular chat message (does not start with "/"), update chat sent count
        stats["chat_sent"] += 1


# ================= RECEIVE HANDLER =================
def handle_server_message(msg):
    global current_room, stats

    t = msg.get("type") # Get the type of the message to determine how to handle it

    if t == "deliver": # If it's a chat message delivered to the room, print it and update stats
        print(f"{msg['timestamp']} :: [{msg['room']}] {msg['from']}: {msg['text']}")
        stats["chat_rcv"] += 1
        stats["char_rcv"] += len(msg["text"])

    elif t == "pm": # If it's a private message delivered to this client, print it and update stats
        print(f"{msg['timestamp']} :: [PM from {msg['from']}] {msg['text']}")
        stats["pm_rcv"] += 1
        stats["char_rcv"] += len(msg["text"])

    elif t == "system": # If it's a system message (like notifications about joining rooms), print it and update stats if it's a room join message
        print(f"{msg['timestamp']} :: * {msg['message']}")

        if "joined room" in msg["message"]: # If the system message indicates that the client has joined a new room, update the current_room and increment rooms_joined stat
            current_room = msg["message"].split()[-1]
            stats["rooms_joined"] += 1

    elif t == "history": # If it's a history message containing past messages for a room, print the history
        room = msg["room"]
        for m in msg["messages"]:
            print(f"{m['timestamp']} :: [{room}] {m['from']}: {m['text']}")

    elif t == "error": # If it's an error message from the server, print the error message
        print(f"{msg['timestamp']} :: * ERROR: {msg['message']}")

    elif t == "ok": # If it's an OK message from the server (like after registration), pass
        pass


# ================= THREADS =================
def receive_thread(sock):
    global running

    while running:
        msg = recv_msg(sock) # Receive a message from the server; if the connection is lost or an error occurs, recv_msg will return None
        if not msg:
            break
        handle_server_message(msg) # Handle the received message based on its type

    stop_client() # If the receive thread exits (due to connection loss or error), stop the client to signal other threads to exit as well


def input_thread(sock):
    global running

    while running: 
        try: # Read user input from the console; if EOF is reached (like Ctrl+D), an EOFError will be raised, which we catch to break the loop and stop the client
            user_input = input()
            if not running:
                break

            if user_input.strip() == "": # If the user input is empty or just whitespace, ignore it and continue to the next iteration of the loop
                continue

            if user_input.startswith("/disconnect"): # If the user types the disconnect command, send a disconnect message to the server and stop the client
                send_msg(sock, {
                    "type": "disconnect",
                    "nickname": nickname,
                    "clientID": clientID,
                    "timestamp": now()
                })
                stop_client()
                break

            send_text(sock, user_input) # For any other user input, treat it as a chat message and send it to the server using the send_text function

        except EOFError:
            break

    stop_client()


def heartbeat_thread(sock):
    global running

    while running:
        time.sleep(HEARTBEAT_INTERVAL) # Sleep for the defined heartbeat interval before sending the next ping message to the server

        if not running: # If the client is no longer running (like if the user has disconnected), break the loop to stop sending heartbeat messages
            break

        ping = { # Construct a ping message to send to the server to indicate that the client is still alive; this can help the server detect if the client has disconnected unexpectedly
            "type": "ping",
            "nickname": nickname,
            "clientID": clientID,
            "timestamp": now()
        }

        send_msg(sock, ping) # Send the ping message to the server; if sending fails (like if the connection is lost), the send_msg function will call stop_client to stop the client


# ================= SUMMARY =================
def print_summary(): # Print a summary of the client's activity, including the start and end times, rooms joined, messages sent and received, and characters sent and received
    stats["end"] = now()
    print(f"Summary: start:{stats['start']}, end:{stats['end']}, room:{current_room}, "
          f"rooms joined:{stats['rooms_joined']}, chat sent:{stats['chat_sent']}, "
          f"chat rcv:{stats['chat_rcv']}, pm sent:{stats['pm_sent']}, "
          f"pm rcv:{stats['pm_rcv']}, char sent:{stats['char_sent']}, "
          f"char rcv:{stats['char_rcv']}")


# ================= MAIN =================
def main():
    global nickname, clientID

    if len(sys.argv) != 5: # Check if the correct number of command-line arguments are provided; if not, print an error message and return
        print("ERR - arg 1")
        return

    host = sys.argv[1] # Get the server host (IP address or hostname) from the command-line arguments; if this is invalid, print an error message and return

    try:
        port = int(sys.argv[2]) # Get the server port number from the command-line arguments and convert it to an integer; if this is not a valid integer or is out of the valid port range, print an error message and return
    except:
        print("ERR - arg 2")
        return

    nickname = sys.argv[3] # Get the client's nickname from the command-line arguments; this will be used to identify the client in the chat; if this is empty or invalid, it may cause issues with registration on the server
    clientID = sys.argv[4] # Get the client's unique ID from the command-line arguments; this should be a unique identifier for the client (like a UUID); if this is empty or invalid, it may cause issues with registration on the server

    try:
        ip = socket.gethostbyname(host) # Resolve the server host to an IP address; if this fails (like if the hostname is invalid), print an error message and return
    except:
        print("ERR - arg 1")
        return

    try:
        # Create a TCP socket and connect to the server using the resolved IP address and port number; if this fails (like if the server is not reachable), print an error message and return
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.connect((ip, port))
    except:
        print("Connection failed")
        return

    stats["start"] = now()
    # Print a message indicating that the ChatClient has started, including the server IP, port, client's nickname, client ID, and the start time; this helps confirm that the client has successfully connected to the server and is ready to send and receive messages
    print(f"ChatClient started with server IP: {ip}, port: {port}, nickname: {nickname}, client ID: {clientID}, Date/Time: {stats['start']}")

    # REGISTER
    reg = {
        "type": "register",
        "nickname": nickname,
        "clientID": clientID,
        "timestamp": now()
    }

    send_msg(sock, reg) # Send a registration message to the server to register this client with the provided nickname and client ID; if registration fails (like if the nickname is already taken), the server will respond with an error message, which will be handled in the receive_thread

    # START THREADS
    threading.Thread(target=receive_thread, args=(sock,), daemon=True).start() # Start a thread to continuously receive messages from the server and handle them; this allows the client to process incoming messages asynchronously while still allowing the user to input messages and send them to the server
    threading.Thread(target=input_thread, args=(sock,), daemon=True).start() # Start a thread to continuously read user input from the console and send it to the server; this allows the user to interact with the chat client and send messages without blocking the main thread
    threading.Thread(target=heartbeat_thread, args=(sock,), daemon=True).start() # Start a thread to send periodic heartbeat (ping) messages to the server to indicate that the client is still alive; this helps the server detect if the client has disconnected unexpectedly and can clean up resources accordingly

    # WAIT
    try:
        while running:
            time.sleep(1)
    except KeyboardInterrupt:
        pass

    sock.close() # Close the socket connection to the server when the client is stopping (like when the user presses Ctrl+C or when the client is stopped due to an error); this helps ensure that resources are cleaned up properly on both the client and server sides
    print_summary() # Print a summary of the client's activity before exiting, including the start and end times, rooms joined, messages sent and received, and characters sent and received; this provides a useful overview of the client's session in the chat

# Run the main function when the script is executed directly; this allows the ChatClient to start and connect to the server when the user runs this script from the command line
if __name__ == "__main__":
    main()