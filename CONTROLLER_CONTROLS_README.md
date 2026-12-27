# Controller Controls for Bitmappy Multi-Controller System

This document provides a comprehensive guide to all controller controls and features in the Bitmappy multi-controller editing system.

## 🎮 **Multi-Controller System Overview**

The Bitmappy tool supports up to **4 simultaneous controllers** with independent navigation, editing, and visual distinction. Each controller is given the first free color, in this order (`MultiControllerManager.CONTROLLER_COLORS` in `src/apps/bitmappy/src/bitmappy/controllers/manager.py`): the first color no other controller holds, so a controller alone is always Red, and one plugged back in takes the color it left free:

- **Red** (255, 0, 0)
- **Green** (0, 255, 0)
- **Blue** (0, 0, 255)
- **Yellow** (255, 255, 0)

### **Which Devices Bitmappy Uses**
- **Mapped game controllers only**: Bitmappy uses a pad that SDL maps as a game controller (its
  controller layer: `CONTROLLER_BUTTON_*` and `CONTROLLER_AXIS_*`, the same on every mapped pad),
  as the engine lists it (`Scene.input_devices`). Every button and trigger is read on that layer.
- **Unmapped devices are not used**: a joystick or pad SDL has no mapping for, and every device
  when the game runs with `--input-mode joystick`, takes no controller slot and does nothing in
  Bitmappy. It says so once in the log, as a warning naming the device.
- **Up to four**: mapped controllers take slots 0 to 3 in the order they appear, each the lowest
  free slot; a fifth takes none, and the log says so.
- **A freed slot starts fresh**: when a controller is unplugged, its slot forgets everything:
  mode, trigger positions, selection, indicators (its canvas marker goes from the screen in
  that frame) and its own steps in the undo and redo history (mode changes and canvas moves),
  so the next controller never undoes or redoes them. A drag in progress ends as if A were
  released (its paint stays one undo step). The next controller to take the slot, often a
  different one, starts in Film Strip Mode.

### **Controller Assignment Strategy**
- **Assignment**: A controller holds a slot from the moment it is found, ready in Film Strip Mode
  on the first frame of the first filmstrip; its first button press assigns it
- **Your first press acts, A or Start**: the first A selects your frame at once; Start activates
  your controller. Whichever comes first gives your controller its color and its film strip
  indicator; either order works (A then Start, or Start then A)
- **Start Button Activation**: Press the Start button (in Film Strip Mode) to activate your controller; it takes the first free color if it has none yet
- **Colors**: The first A or Start gives your controller the first free color (the first of Red, Green, Blue, Yellow that no other controller holds: Red and Green held, Red unplugged, a new controller takes Red). Each later Start moves it to the next free color (skipping colors other controllers hold, wrapping after Yellow), so pressing Start again re-colors it; if every other color is held, it keeps its own. A never re-colors
- **Initial Position**: Controller indicators start on the first frame of the first filmstrip after activation

## 🔄 **Mode Switching System**

Controllers step through the editing modes with the analog triggers (`ModeSwitcher.handle_trigger_input` in `src/apps/bitmappy/src/bitmappy/controllers/modes.py`). A press is the trigger crossing 40% of its travel, with a 100 ms debounce:

### **Mode Switching Controls**
- **L2 Trigger**: Step forward: Film Strip -> Canvas -> A Slider -> R Slider -> G Slider -> B Slider -> Film Strip
- **R2 Trigger**: Step back: B Slider -> G Slider -> R Slider -> A Slider -> Canvas -> Film Strip (R2 does nothing in Film Strip Mode)
- **L2 + R2 together**: L2 wins (there is no chord), except in Film Strip Mode, where both together do nothing
- **Trigger range**: a trigger reads 0% released to 100% fully pulled on the controller layer,
  the same on every mapped pad; a released trigger never counts as a press

### **Available Modes**
1. **Film Strip Mode** (Default) - Frame and animation navigation
2. **Canvas Mode** - Pixel editing and painting
3. **Slider Mode** - Color adjustment (A, R, G and B slider modes)

## 📱 **Film Strip Mode Controls**

*Default mode for frame and animation navigation*

### **Navigation Controls**
- **D-Pad Left**: Previous frame
- **D-Pad Right**: Next frame
- **D-Pad Up**: Previous animation
- **D-Pad Down**: Next animation
- **Left Shoulder (L1)**: Previous frame (alternative)
- **Right Shoulder (R1)**: Next frame (alternative)

### **Selection Controls**
- **A Button (Cross)**: Select current frame
- **Start Button**: Activate controller

### **Editing Controls**
- **B Button (Circle)**: Undo operation
- **X Button (Square)**: Redo operation (only when frame is visible)
- **Y Button (Triangle)**: Toggle onion skinning for selected frame

### **Visual Indicators**
- Colored triangle indicators show controller positions on film strips
- **Shared Frames**: Indicators on the same frame are drawn side by side, 8 pixels apart and centered above it (the keyboard's white triangle first, then Red, Green, Blue, Yellow)
- Independent scrolling and navigation per controller

## 🎨 **Canvas Mode Controls**

*Mode for pixel editing and painting*

### **Movement Controls**
- **D-Pad Left**: Start continuous movement left (hold for acceleration)
- **D-Pad Right**: Start continuous movement right (hold for acceleration)
- **D-Pad Up**: Start continuous movement up (hold for acceleration)
- **D-Pad Down**: Start continuous movement down (hold for acceleration)

### **Painting Controls**
- **A Button (Cross)**: Start/continue painting (drag to paint continuously; disabled while the selected frame is hidden)
- **B Button (Circle)**: Undo operation
- **X Button (Square)**: Redo operation (only when frame is visible)
- **Y Button (Triangle)**: Toggle selected frame visibility on canvas

### **Advanced Painting Controls**
- **Left Shoulder (L1)**:
  - **Without A**: Jump 8 pixels left (horizontal fill direction)
  - **With A**: Paint 8 pixels left (horizontal fill direction)
  - **Vertical fill direction**: Jump (or, with A, paint) 8 pixels up
- **Right Shoulder (R1)**:
  - **Without A**: Jump 8 pixels right (horizontal fill direction)
  - **With A**: Paint 8 pixels right (horizontal fill direction)
  - **Vertical fill direction**: Jump (or, with A, paint) 8 pixels down

### **Fill Direction**
- Each controller's fill direction is HORIZONTAL by default; clicking the **left stick (L3)** switches it between horizontal and vertical (`ControllerSelection.toggle_fill_direction`)

### **Eraser**
- Clicking the **right stick (R3)** turns the eraser on or off (the same as the **E** key): while it is on, painting leaves transparent pixels, and the color well shows the transparency checkerboard. Picking a color turns it off
- Transparent pixels show as a gray checkerboard on the canvas, in the film strip and in the color well, and translucent pixels show their color blended over it; opaque magenta is a color like any other
- The color well is split: its left half shows the brush color opaque, whatever its alpha, and its right half shows it as painting it looks, blended over the checkerboard (over magenta while **M** is held)

### **Visual Indicators**
- 50% transparent colored squares show controller positions on canvas
- Smart collision avoidance for overlapping indicators
- Real-time position tracking with undo/redo support

### **Canvas Rendering System**
- **Selected Frame**: Always draws at full opacity on top of the canvas
- **Onion Skinning**: May be enabled for easy back-and-forth comparison with other frames (Y in Film Strip Mode toggles it for the selected frame)
- **Triangle Button**: In Canvas Mode, Y hides or shows the selected frame so the onion skinning layers can be compared

## 🎨 **Slider Mode Controls**

*Mode for color adjustment and palette editing*

### **Slider Navigation**
- **D-Pad Up**: Navigate to previous slider (B → G → R → A, wrapping)
- **D-Pad Down**: Navigate to next slider (A → R → G → B, wrapping)

### **Slider Adjustment**
- **D-Pad Left**: Start continuous decrease (hold for acceleration)
- **D-Pad Right**: Start continuous increase (hold for acceleration)
- **Left Shoulder (L1)**: Start continuous decrease by 8 (hold for acceleration)
- **Right Shoulder (R1)**: Start continuous increase by 8 (hold for acceleration)

### **Other Buttons**
- **A, B, X, Y**: No action in slider mode (switch modes to undo or redo)

### **Available Sliders**
- **A Slider**: Alpha (opacity) component (0-255)
- **R Slider**: Red color component (0-255)
- **G Slider**: Green color component (0-255)
- **B Slider**: Blue color component (0-255)

### **Visual Indicators**
- Colored indicators show controller positions on sliders
- Real-time color well updates
- Independent slider control per controller

## ⌨️ **Keyboard Shortcuts**

*Additional keyboard controls for enhanced workflow*

### **General Controls**
- **Ctrl+Z**: Undo operation
- **Ctrl+Shift+Z** or **Ctrl+Y**: Redo operation
- **Ctrl+C / Ctrl+V**: Copy / paste the selected frame
- **Ctrl+Shift+Arrow Keys**: Pan the canvas
- **O**: Toggle onion skinning on/off. It starts off (at launch and for every opened or new
  sprite), so the first O always shows it. Turning it on with no frame of the current animation
  marked by hand marks three frames holding the current one, in place of the marks O made before
  (the current and next two on the first frame, the one before and after in the middle, the two
  before on the last); fewer than three frames marks them all. With frames marked by hand, O only
  shows or hides them. Marked frames show a yellow dot on their thumbnail while onion skinning is
  on. Marks stay on their frames when frames are added, deleted or moved
- **Shift+click** a film strip frame: mark or unmark it as an onion layer by hand, which O keeps
  (Y in Film Strip Mode does the same for the selected frame; opening or dropping a sprite and a
  new canvas mark none). Right-click picks up the
  frame's color instead
- **E**: Toggle the eraser (painting leaves transparent pixels)
- **M** (hold): Show transparent pixels as magenta instead of the checkerboard while held, on the
  canvas, the color well and the film strips (display only)
- **Space**: Toggle animation play/pause
- **Esc** or **Q** (released, with no text box active), the window's close button, or **Cmd+Q**
  on macOS: quit. With unsaved changes (Save would write something other than what was last
  saved, opened or made new; undoing back to the saved picture counts as saved) Bitmappy asks
  first (see [Quitting](#quitting))

### **Navigation Controls**
- **Left / Right Arrows**: Previous / next frame
- **Up / Down Arrows**: Previous / next animation (previous / next slider while a controller is in Slider Mode)
- **0-9**: Select specific frame (0-9)

## 🚪 **Quitting**

- **Back** (any controller, even one not yet activated): quit, as Esc does.
- With nothing unsaved, every quit ends Bitmappy at once. With unsaved changes it shows the quit
  prompt over the editor: **Save...** (focused), **Quit without saving**, **Cancel**.
  - Keyboard: Left/Right or Tab move the focus, Enter or Space choose, Esc cancels.
  - Controller: D-pad Left/Right move the focus, A chooses, B cancels.
  - Mouse: click a button.
- **Save...** opens the Save dialog; once the file is written, Bitmappy quits. Cancelling the Save
  dialog, or a save that fails, goes back to the drawing with nothing lost.
- On the desktop, saving under a name a file has already, from the menu or from the quit prompt,
  asks "Replace `<name>`?" in the same kind of dialog, with **Replace** and **Cancel** and the
  focus on Cancel: Cancel (Esc, controller B) writes nothing and goes back to the Save dialog,
  Replace saves. In a browser a save is a download, which replaces nothing: it asks nothing.
- Another quit while the prompt or a Save dialog is open (the close button again, Cmd+Q, Q) is
  ignored: the dialog stays until it is answered.
- A sprite the AI made counts as unsaved until you save it (it is in no file of yours).
- Back, and the prompt's D-pad, A and B, are read from controllers SDL knows as game
  controllers, as the rest of Bitmappy's controller support is; a pad it sees only as a joystick
  can't open or answer the prompt (use the keyboard or the mouse).

## 🔄 **Undo/Redo System**

### **Controller Position Undo/Redo**
- **Position Changes**: Undo/redo controller position movements
- **Mode Changes**: Undo/redo controller mode switches
- **Smart Tracking**: Continuous movements tracked as single operations
- **Shared History**: All controllers and the keyboard share one undo/redo history

### **Operation Types**
- **Pixel Changes**: Undo/redo pixel-level edits
- **Frame Operations**: Undo/redo frame additions, deletions, reordering
- **Animation Operations**: Undo/redo animation-level changes
- **Controller Operations**: Undo/redo controller positions and modes

## 🎯 **Advanced Features**

### **Collaborative Editing**
- **Multi-User Support**: Up to 4 simultaneous controllers
- **Independent Navigation**: Each controller operates independently
- **Conflict Resolution**: Smart handling of simultaneous edits
- **Real-Time Updates**: Live updates across all controllers

### **Visual Management**
- **Collision Avoidance**: Smart positioning for overlapping indicators
- **Mode-Based Rendering**: Show/hide indicators based on controller mode
- **Color Distinction**: Unique colors for each controller
- **Position Preservation**: Maintain positions when switching modes

### **Performance Optimization**
- **Efficient Rendering**: Optimized for multiple controllers
- **Memory Management**: Smart cleanup and resource management
- **Real-Time Tracking**: Minimal performance impact
- **Continuous Movement**: Smooth acceleration and deceleration

## 🐛 **Known Issues**

### **Minor Bugs (Livable but Annoying)**
- **Slider Continuous Movement**: Occasional issues with slider stopping on key release
- **Rapid Movement Tracking**: May occasionally miss very rapid controller movements
- **Mode Switching Edge Cases**: Complex controller interactions may have edge cases

### **Workarounds**
- **Slider Issues**: Release and re-press D-pad buttons if sliders don't stop
- **Movement Tracking**: Use deliberate movements for better tracking
- **Mode Switching**: Ensure triggers are fully pressed for reliable switching

## 🚀 **Future Improvements**

### **Planned Enhancements**
- **Enhanced Continuous Movement Detection**: Better detection of continuous movements
- **Improved Slider Handling**: More reliable slider button release handling
- **Undo/Redo Visualization**: Visual representation of undo/redo history
- **Performance Optimizations**: Further optimizations for high-frequency movements

### **Advanced Features**
- **Network Support**: Remote controller support
- **Cloud Collaboration**: Cloud-based collaborative sessions
- **Advanced Conflict Resolution**: More sophisticated conflict handling

## 📋 **Quick Reference**

### **Mode Switching**
- **L2**: Next mode (Film Strip -> Canvas -> A -> R -> G -> B -> Film Strip)
- **R2**: Previous mode (B -> G -> R -> A -> Canvas -> Film Strip; nothing in Film Strip)

### **Common Controls**
- **Back**: Quit (asks first with unsaved changes)
- **A**: Select/Paint (mode dependent)
- **B**: Undo (Film Strip and Canvas modes)
- **X**: Redo (Film Strip and Canvas modes, while the selected frame is visible)
- **Y**: Toggle features (mode dependent)
- **D-Pad**: Navigation/Movement
- **Shoulders**: Advanced navigation/Painting

### **Controller Colors** (the first free color, in this order)
- Red
- Green
- Blue
- Yellow

## 🔧 **Technical Details**

### **System Requirements**
- **Controllers**: Up to 4 simultaneous mapped game controllers (unmapped joysticks are not used)
- **Input Support**: D-pad, triggers, face buttons, shoulder buttons and the left stick's click (L3); stick motion is ignored
- **Visual System**: Triangles (film strip), 50% transparent squares (canvas) and circles (sliders), with collision avoidance
- **Undo/Redo**: Comprehensive operation tracking and history management

### **Performance Considerations**
- **Real-Time Updates**: Optimized for smooth performance
- **Memory Management**: Efficient resource usage
- **Collision Detection**: Smart positioning algorithms
- **Continuous Movement**: Acceleration and deceleration handling

---

*This document covers the complete controller control system for the Bitmappy multi-controller editing system. For technical implementation details, see the source code and test files.*
