# Best fit

## Idea
Put each item in the fullest bin that still has room.

## Works well on
Streams with many small items.

## Weaknesses
Never keeps room for a likely later item.

## Usage
Packer(capacity, seed).place(item, residuals)
