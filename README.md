# EARTH EXPLORE

### ▶ Demo video: [Watch the demo (1 min 34 s, with sound)](docs/demo/Earth_Explore_demo.mp4)

🎧 *Wear headphones for a better experience: narration, music and nature sounds are a big part of the app.*

## Description

Earth Explore is a 3D app, written in Python, that lets you explore four of Earth's ecosystems: the Amazon Rainforest, the African Savannah, the Arctic Tundra and a Coral Reef.

You spin a 3D globe, pick a place, listen to a narrated introduction, and then walk around a living 3D world full of animals. Every animal is part of a real simulation: it eats, moves, hunts, has babies and dies. In the Lab you can change the climate (temperature, water, food) and watch on live charts how the animal populations react.

## Features

* 3D globe you can spin and zoom, with the four ecosystems marked on it.
* Narrated introduction for each place: location, climate, biodiversity, food web and relationships.
* Living 3D worlds with 24 animated animal species, plants, weather effects and realistic lighting.
* Click any animal to follow it and learn facts about it (it can read them aloud).
* Simulation Lab: change temperature, water and food, add predators, and watch the results on live charts, with a plain-language summary of what changed.
* Compare mode: run two scenarios side by side.
* Original music and nature sounds for every ecosystem, plus a narrator voice.
* Real facts about every animal and place, with sources in [docs/BIBLIOGRAPHY.md](docs/BIBLIOGRAPHY.md).

## Installation

You need Python 3.10 or newer.

Option A: download the app (easiest)

1. Go to the [Releases page](../../releases/latest) and download `earth-explore-<date>.zip`.
2. Unzip it.
3. Open a terminal in the unzipped `earth-explore` folder and install the libraries:

```bash
pip install -r requirements.txt
```

Option B: clone the repository

```bash
git clone <this repository's URL>
cd earth-explore
pip install -r requirements.txt
```

On a Mac, type `python3` and `pip3` instead of `python` and `pip`.

## How to run it

In the `earth-explore` folder, run:

```bash
python main.py
```

(Mac: `python3 main.py`. Add `--fullscreen` for full screen, or `--lite` if your computer is slow.)

Then:

1. A "wear headphones" screen appears. Click or press any key to continue.
2. Spin the globe by dragging, and scroll to zoom.
3. Click a place on the globe (or in the list on the left), then click Enter simulation.
4. Watch the introduction, or click Skip intro. Then click Enter environment.
5. Explore the 3D world: drag to look around, scroll to zoom, W A S D to move. Click an animal to follow it.
6. Open the Lab with the Lab button. Move the sliders, press Run, and watch the charts change. Reset starts over.
7. Click Globe to go back and pick another place.

Useful keys: F1 help · Esc go back · M mute · Space pause.

## Reflection

### Lessons learned
I have enjoyed working on this project. It was a strong learning experience: even though so many techniques were learned in class, it is exciting to have the freedom to develop a simulation. One thing that I learned early in the development of this project is choosing battles. I found it hard to determine what I could and could not do, how I would be constrained by time and resources, and when to leave an idea behind.

I initially thought the application would be done in less than 2 days, especially with the help of AI models, however I found this expectation to be untrue. Even after a few weeks working on this project there is still so much that I see could be fixed or improved, and my project doesn't look exactly like I wanted it to. Quite frankly, I think that even if I kept working on this project for years I would never see the end of it, as there would always be something to improve or a functionality to debug. At first the project was supposed to be in a 2D environment, but then that night I watched a video about 3D environments in Blender and I was set on making a real environment that felt more alive in the app. Even though it doesn't use Blender, it uses Panda3D to run the environments and animals.

This came with other challenges, most notably learning how to integrate a 3D rendering engine into the Python application. Since this wasn't an app or a video game, developing those environments is much different than doing so in Unreal Engine, for example. A problem that came from this change was that I needed to find 3D models for the animals.

However, a library of 24 animals can be extremely expensive to buy and would be in different styles. So I used Claude and Higgsfield to model all of them, because it would have taken me months to make them in Blender by hand. Each animal that you see in the simulation was specially made for this project and is therefore unique to it. However, with the 3D models of the animals came another problem that I hadn't anticipated: animations. Animal movement needs to be animated or else they will just float and move around the map, so once again, with the help of Claude, skeletons were put in each species for skeletal animation. This was a big lesson about optimization, where the animation movements were separated into body types, such as birds, primates and fish.

Another aspect that I learned through the development of this project is how the code should react when the app has unavailable resources. For example, when loading animal images in the key species area and when you click on them in the app, there is a system that checks whether they are already loaded and stored in a cache. If they aren't, the program tries to retrieve them from the asset directory. However, sometimes there may be instances where the images are missing or corrupted, so an exception handling and fallback system that generates a placeholder image was implemented.

### Opportunities
If I had more time to work on this app, one obvious feature that could be improved is having all 7 different environments: forests, grasslands, deserts, tundra, alpine regions, freshwater systems and ocean, with as many different ecosystems as possible within each of those environments.

There could be a greater variety of animals, as well as more functionality that changes the outcome of the population. Currently the population of the different species is the only measure affected by changes in the environment; more could be added where everything is tied into other measures. For example, more animals use more resources, so resources go down and the animals may starve or get attacked more easily. It would also be possible to make visual changes in the environment: for example, if water availability is 20% lower than in the previous case, you could see its quantity decrease on the map. It would also be interesting to add different weather, such as snow storms in the Arctic, tropical rain in the rainforest and heat waves in the savannah.

Another thing that could be improved is the 3D models and their animations. In their current state I would say that many animations are placeholders to make the app coherent, but they lack observable quality. There are bugs such as animals walking into others and quite literally merging into each other. Sometimes the animations are just not that good, especially for birds, to the point where it can hurt to look at them. If I develop the app further in the future, I would definitely work on this, as well as making the environments better looking.

The last thing I would wish to improve upon if I keep going with the app is optimization. On my Mac with the M3 chip, environments don't run at 60 fps, and some, like the tropical rainforest, run below 30 fps; a strong system is needed for the app to run smoothly. I would try to make the app easy to run so that it doesn't overheat computers.

All of those are things that could be improved and expanded in the future to make the experience feel more authentic and immersive.

### Wins
The biggest win from this whole project was being able to submit it on time. There was so much to make sure worked together, such as making sure that all of the narrator audio was recorded and played with the right animals and environments. There was some last-minute debugging to do with the graphs as well, where they would get stuck after a certain number of days and stay stagnant, so the user wouldn't see the change in the population. Another problem that jeopardized the on-time submission of this project was the Quixel Megascans library licence: its textures couldn't be added to the repository, so new textures needed to be added, as well as 3D models for the trees in the environments and the coral decorations.

Another win, in my opinion, is the final product. Even though there is so much to improve in the app, I am still proud of the end result as my first ever big Python project. I think that for a first project the task was somewhat ambitious for me, and in some ways the project has many flaws that I didn't anticipate and is far from perfect, but I still think I surpassed what I thought was achievable from the initial idea for this project.

Finally, the biggest win I got out of this project is a real passion for software development and coding. Before this assignment I was somewhat interested in computer science, but this project was eye-opening as to what can be done through coding: there is no limit or ceiling on what you can do. I have loved doing this project so much that I have started looking to sign up for a few hackathons, and I will be developing my own app over the Christmas break! I think this win doesn't come exclusively from doing this project, but also from the guidance of Professor Ferdousi, who has a real passion for the subject and really tried to help the students throughout the course.

### Contact
If you have any questions about this project, or would like to talk about it more extensively, please do not hesitate to email me at 25bjd3@queensu.ca.

### Use of AI
Claude Opus 5.5 and Fable 5.2 were used for this project: for 3D design, for writing lines of code that were too complicated for my level, for some of the project architecture, and for making the animal skeletons. They also gave me guidance on some tasks.

Higgsfield was used to make the narrator's voice and the music, as well as the different ambient sounds of the environments. Each environment has its own soundtrack. Some of the 3D models were also made using Higgsfield, from creating the reference images to providing textures.

If you have more questions about AI usage, please contact me!

## Credits

Assets and licences: [docs/CREDITS.md](docs/CREDITS.md) · Sources (MLA): [docs/BIBLIOGRAPHY.md](docs/BIBLIOGRAPHY.md) · Technical details: [docs/TECHNICAL.md](docs/TECHNICAL.md)
