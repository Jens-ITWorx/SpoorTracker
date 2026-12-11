import { describe, expect, it } from 'vitest';
import { boardSharePath, shareUrl, trainSharePath } from './share';

describe('share links', () => {
  it('bouwt een treinlink zonder BE.NMBS.-prefix', () => {
    expect(trainSharePath('BE.NMBS.IC1832')).toBe('/trains/IC1832');
    expect(trainSharePath(' IC 1832 ')).toBe('/trains/IC%201832');
  });

  it('bouwt een bordlink met of zonder station', () => {
    expect(boardSharePath('Gent-Sint-Pieters')).toBe('/board?station=Gent-Sint-Pieters');
    expect(boardSharePath('Brussel-Zuid/Bruxelles-Midi')).toBe('/board?station=Brussel-Zuid%2FBruxelles-Midi');
    expect(boardSharePath('')).toBe('/board');
  });

  it('maakt er een absolute URL van', () => {
    expect(shareUrl('/board?station=Gent', 'https://spoor.example')).toBe('https://spoor.example/board?station=Gent');
  });
});
