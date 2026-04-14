Graeson Tyree
To run this application you must first execute ChatServer.py. The command line input should be formatted
along the lines of "(python version) (ChatServer.py) (Port #)". This needs no compiling as it is made with
Python. Running this correctly will give you the (IP, Port, Date & Time) of the initialized server.
Now clients are able to join the server with ChatClient.py from the command line.
This input is formatted as "(python version) (ChatClient.py) (IP) (Port #) (Nickname) (ClientID)" where
Nickname and ClientID are unique identifiers that are decided on at input.
Once connected to a live server, a client starts out in the lobby, which is the main room. From here,
there are many different commands the client can do, as well as just typing out messages to the lobby room
Commands:
/join <room>: Join/Create a room. If the room name is already taken, join it. If not, a room will be created with that name

/leave: Leave a current room and return to lobby (Does not do anything in lobby)

/rooms: Reveals a list of active rooms (rooms that have a client in them)

/who <room>: List nicknames currently in the dedicated room

/msg <nickname> <text>: Sends a private message to a specific nickname (no matter what rooms sender/receiver are in)

/nick <newNickname>: Change your nickname (must remain unique)

/disconnect: Disconnect from the server (Gracefully lmao)

Any text without a preceding "/" while in a specific room will show that message to ONLY the room you are in

Be safe and have fun :)
