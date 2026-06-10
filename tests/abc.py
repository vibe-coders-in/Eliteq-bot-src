slotlist = [{
    "slot": "05",
    "team_name": "Team HOSTILE GENESI",
    "players": [
        "MBxCrystalXVII",
        "GyaraDosS",
        "MBxRAiNwNL",
        "NostoXBJ"
    ]
},
{
    "slot": "06",
    "team_name": "Team Hunter Esports",
    "players": [
        "RixxiePlayzzz",
        "BilluxBadmosh",
        "AltafJaTT",
        "JavaidPEER"
    ]
}]

result = [{
    "rank": 2,
    "players": [
        {"name": "MBxCrystaLXVII", "kills": 5},
        {"name": "NostoXBJ", "kills": 5},
        {"name": "GyaraDosS", "kills": 1},
        {"name": "MBxRAINwnL", "kills": 1}
    ]
},
{
    "rank": 9,
    "players": [
        {"name": "BilluxBadmosh", "kills": 0},
        {"name": "RixxiePlayzzz", "kills": 1},
        {"name": "JavaidPEER", "kills": 0},
        {"name": "AltafJaTT", "kills": 3}
    ]
}]

def merge_slotlist_and_result(slotlist, result):
    final_result = []

    # Create a player-to-team mapping for quick lookup
    player_to_team = {}
    for team in slotlist:
        for player in team['players']:
            player_to_team[player.lower()] = {
                'team_name': team['team_name'],
                'slot': team['slot']
            }

    # Iterate over the result and calculate total kills per team
    for team_result in result:
        team_kills = 0
        team_name = None

        for player_data in team_result['players']:
            player_name = player_data['name'].lower()
            if player_name in player_to_team:
                team_kills += player_data['kills']
                if not team_name:
                    team_name = player_to_team[player_name]['team_name']

        if team_name:  # Only add if a valid team was matched
            final_result.append({
                'rank': team_result['rank'],
                'team_name': team_name,
                'total_kills': team_kills
            })

    return final_result
output = merge_slotlist_and_result(slotlist, result)
print(output)