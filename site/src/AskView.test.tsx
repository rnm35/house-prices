import { render, screen } from '@testing-library/react'
import { AnswerText } from './AskView'

test('answer lines starting with a dash become a list, after their intro', () => {
  render(<AnswerText text={'Cheapest first:\n- DH6: £124,950\n- DH7: £138,000\n\nDH1 is just over.'} />)
  expect(screen.getByText('Cheapest first:')).toBeInTheDocument()
  expect(screen.getAllByRole('listitem').map((li) => li.textContent)).toEqual(['DH6: £124,950', 'DH7: £138,000'])
  expect(screen.getByText('DH1 is just over.').tagName).toBe('P')
})

test('an answer without a list stays as paragraphs', () => {
  render(<AnswerText text={'One.\n\nTwo.'} />)
  expect(screen.queryByRole('list')).toBeNull()
  expect(screen.getByText('Two.').tagName).toBe('P')
})
